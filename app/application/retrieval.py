"""Retrieval: query embedding -> ACL-filtered search -> fusion -> optional rerank -> top-k.

Authorization happens inside the repository query (SQL WHERE on tenant + document ACL),
before ranking, so unauthorized chunks are never candidates and cannot reach a prompt.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from uuid import UUID

import structlog

from app.application import prompts
from app.core import metrics
from app.core.config import SearchMode
from app.domain.entities import Principal, RetrievedChunk, SearchFilters, TokenUsage
from app.domain.errors import ProviderError
from app.domain.ports import ChatModel, EmbeddingProvider, UnitOfWorkFactory

log = structlog.get_logger(__name__)


@dataclass(slots=True)
class RetrievalResult:
    chunks: list[RetrievedChunk]
    query: str  # the query actually searched (after optional rewrite)
    usage: list[TokenUsage] = field(default_factory=list)
    timings_ms: dict[str, float] = field(default_factory=dict)
    candidates: int = 0


def reciprocal_rank_fusion(
    ranked_lists: Sequence[Sequence[RetrievedChunk]], *, k: int
) -> list[RetrievedChunk]:
    """RRF (Cormack et al., 2009): score(d) = sum over lists of 1 / (k + rank_d).

    Rank-based, so it needs no score calibration between cosine similarity and ts_rank,
    which live on incomparable scales. k=60 is the value from the paper.
    """
    merged: dict[UUID, RetrievedChunk] = {}
    scores: dict[UUID, float] = {}
    for ranked in ranked_lists:
        for rank, chunk in enumerate(ranked, start=1):
            scores[chunk.chunk_id] = scores.get(chunk.chunk_id, 0.0) + 1.0 / (k + rank)
            existing = merged.get(chunk.chunk_id)
            if existing is None:
                merged[chunk.chunk_id] = chunk
            else:  # keep whichever signals each list contributed
                existing.similarity = (
                    existing.similarity if existing.similarity is not None else chunk.similarity
                )
                existing.keyword_rank = (
                    existing.keyword_rank
                    if existing.keyword_rank is not None
                    else chunk.keyword_rank
                )
    for chunk_id, chunk in merged.items():
        chunk.fused_score = round(scores[chunk_id], 6)
    return sorted(merged.values(), key=lambda c: c.fused_score, reverse=True)


class RetrievalService:
    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        embedder: EmbeddingProvider,
        chat_model: ChatModel,
        candidate_k: int,
        rrf_k: int,
    ) -> None:
        self._uow_factory = uow_factory
        self._embedder = embedder
        self._chat = chat_model
        self._candidate_k = candidate_k
        self._rrf_k = rrf_k

    async def retrieve(
        self,
        principal: Principal,
        query: str,
        *,
        top_k: int,
        mode: SearchMode,
        filters: SearchFilters,
        similarity_threshold: float,
        rerank: bool = False,
        rewrite: bool = False,
    ) -> RetrievalResult:
        result = RetrievalResult(chunks=[], query=query)

        if rewrite:
            with _timer(result, "rewrite"):
                result.query = await self._rewrite(query, result)

        with _timer(result, "embedding"):
            embedded = await self._embedder.embed_query(result.query)
        result.usage.append(embedded.usage)
        metrics.record_tokens(embedded.usage, kind="query_embedding")
        vector = embedded.vectors[0]

        candidate_k = max(self._candidate_k, top_k)
        with _timer(result, "retrieval"):
            async with self._uow_factory() as uow:
                semantic: list[RetrievedChunk] = []
                keyword: list[RetrievedChunk] = []
                if mode in (SearchMode.SEMANTIC, SearchMode.HYBRID):
                    semantic = await uow.chunks.semantic_search(
                        principal,
                        query_embedding=vector,
                        embedding_model=self._embedder.model,
                        filters=filters,
                        limit=candidate_k,
                    )
                    # Threshold applies to semantic candidates only: a lexical match on an
                    # exact term (error code, policy number) is evidence even at low cosine.
                    semantic = [
                        c for c in semantic if (c.similarity or 0.0) >= similarity_threshold
                    ]
                if mode in (SearchMode.KEYWORD, SearchMode.HYBRID):
                    keyword = await uow.chunks.keyword_search(
                        principal,
                        query_text=result.query,
                        query_embedding=vector,
                        embedding_model=self._embedder.model,
                        filters=filters,
                        limit=candidate_k,
                    )
        lists = [lst for lst in (semantic, keyword) if lst]
        candidates = reciprocal_rank_fusion(lists, k=self._rrf_k)
        result.candidates = len(candidates)

        if rerank and len(candidates) > 1:
            with _timer(result, "rerank"):
                candidates = await self._rerank(result.query, candidates, result)

        result.chunks = candidates[:top_k]
        return result

    async def _rewrite(self, query: str, result: RetrievalResult) -> str:
        try:
            response = await self._chat.complete_json(
                system=prompts.REWRITE_SYSTEM_PROMPT,
                user=f"Question: {prompts.neutralize(query)}",
                schema_name="query_rewrite",
                schema=prompts.REWRITE_SCHEMA,
                max_output_tokens=200,
            )
        except ProviderError as exc:
            log.warning("retrieval.rewrite_failed", error=str(exc))
            return query
        result.usage.append(response.usage)
        metrics.record_tokens(response.usage, kind="rewrite")
        rewritten = str(response.data.get("query", "")).strip()
        return rewritten or query

    async def _rerank(
        self, query: str, candidates: list[RetrievedChunk], result: RetrievalResult
    ) -> list[RetrievedChunk]:
        """LLM listwise reranking. Degrades to fused order if the provider fails."""
        passages = [(f"P{i}", c.content[:1500]) for i, c in enumerate(candidates, start=1)]
        try:
            response = await self._chat.complete_json(
                system=prompts.RERANK_SYSTEM_PROMPT,
                user=prompts.build_rerank_prompt(query, passages),
                schema_name="rerank_scores",
                schema=prompts.RERANK_SCHEMA,
                max_output_tokens=40 * len(passages) + 50,
            )
        except ProviderError as exc:
            log.warning("retrieval.rerank_failed", error=str(exc))
            return candidates
        result.usage.append(response.usage)
        metrics.record_tokens(response.usage, kind="rerank")
        by_id = {f"P{i}": c for i, c in enumerate(candidates, start=1)}
        for item in response.data.get("scores", []):
            chunk = by_id.get(str(item.get("id")))
            if chunk is not None:
                try:
                    chunk.rerank_score = float(item.get("score", 0.0))
                except (TypeError, ValueError):
                    continue
        # Stable sort keeps the fused order as the tie-breaker; unscored passages sink.
        return sorted(
            candidates,
            key=lambda c: c.rerank_score if c.rerank_score is not None else -1.0,
            reverse=True,
        )


class _timer:
    def __init__(self, result: RetrievalResult, stage: str) -> None:
        self._result = result
        self._stage = stage

    def __enter__(self) -> None:
        self._start = time.perf_counter()

    def __exit__(self, *exc: object) -> None:
        elapsed = time.perf_counter() - self._start
        self._result.timings_ms[self._stage] = round(elapsed * 1000, 2)
        metrics.RAG_STAGE_LATENCY.labels(self._stage).observe(elapsed)
