"""RAG use case: retrieve -> build context -> prompt -> generate -> verify citations.

Grounding is enforced in code, not only requested in the prompt:
* the model can only cite ids of sources it was actually given; anything else is stripped;
* an answer that claims evidence but carries no valid citation is suppressed and replaced
  by the insufficient-evidence fallback;
* when retrieval returns nothing above the similarity threshold, the LLM is not called at
  all (no cost, no opportunity to hallucinate).
"""

from __future__ import annotations

import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, field

import structlog

from app.application import prompts
from app.application.pricing import CostCalculator
from app.application.retrieval import RetrievalService
from app.core import metrics
from app.core.config import SearchMode
from app.domain.entities import (
    Answer,
    Citation,
    Principal,
    QueryLogEntry,
    RetrievedChunk,
    SearchFilters,
    TokenUsage,
)
from app.domain.errors import ValidationFailedError
from app.domain.ports import ChatModel, Tokenizer, UnitOfWorkFactory

log = structlog.get_logger(__name__)

NO_EVIDENCE_ANSWER = (
    "I could not find information in the documents you have access to that answers this question."
)
UNGROUNDED_ANSWER = "I could not produce an answer that is verifiably supported by your documents."
_INLINE_CITATION = re.compile(r"\[(S\d+)\]")
_SOURCE_OVERHEAD_TOKENS = 40  # tags + attributes per source


@dataclass(frozen=True, slots=True)
class RagOptions:
    top_k: int
    mode: SearchMode
    similarity_threshold: float
    rerank: bool
    rewrite: bool
    filters: SearchFilters = field(default_factory=SearchFilters)


@dataclass(frozen=True, slots=True)
class ContextSource:
    source_id: str
    chunk: RetrievedChunk


def pages_label(start: int | None, end: int | None) -> str | None:
    if start is None:
        return None
    return str(start) if end in (None, start) else f"{start}-{end}"


def build_context(
    chunks: Sequence[RetrievedChunk], tokenizer: Tokenizer, *, max_tokens: int
) -> list[ContextSource]:
    """Pack ranked chunks into the context budget, best first. Lower-ranked chunks that do
    not fit are dropped rather than truncated, so every citation points at a whole chunk."""
    sources: list[ContextSource] = []
    used = 0
    for chunk in chunks:
        cost = tokenizer.count(chunk.content) + _SOURCE_OVERHEAD_TOKENS
        if used + cost > max_tokens:
            continue
        sources.append(ContextSource(f"S{len(sources) + 1}", chunk))
        used += cost
    return sources


class RagService:
    def __init__(
        self,
        *,
        retrieval: RetrievalService,
        chat_model: ChatModel,
        tokenizer: Tokenizer,
        costs: CostCalculator,
        uow_factory: UnitOfWorkFactory,
        max_context_tokens: int,
        max_output_tokens: int,
        max_question_chars: int,
        embedding_model: str,
    ) -> None:
        self._retrieval = retrieval
        self._chat = chat_model
        self._tok = tokenizer
        self._costs = costs
        self._uow_factory = uow_factory
        self._max_context_tokens = max_context_tokens
        self._max_output_tokens = max_output_tokens
        self._max_question_chars = max_question_chars
        self._embedding_model = embedding_model

    async def answer(
        self,
        principal: Principal,
        question: str,
        options: RagOptions,
        *,
        request_id: str | None = None,
    ) -> Answer:
        question = question.strip()
        if not question:
            raise ValidationFailedError("question must not be empty")
        if len(question) > self._max_question_chars:
            raise ValidationFailedError(f"question exceeds {self._max_question_chars} characters")
        started = time.perf_counter()
        flags: list[str] = []
        if prompts.detect_injection(question):
            flags.append("question_injection_suspected")
            metrics.INJECTION_FLAGS.labels("question").inc()

        retrieval = await self._retrieval.retrieve(
            principal,
            question,
            top_k=options.top_k,
            mode=options.mode,
            filters=options.filters,
            similarity_threshold=options.similarity_threshold,
            rerank=options.rerank,
            rewrite=options.rewrite,
        )
        usage: list[TokenUsage] = list(retrieval.usage)
        timings = dict(retrieval.timings_ms)
        sources = build_context(retrieval.chunks, self._tok, max_tokens=self._max_context_tokens)

        if any(prompts.detect_injection(s.chunk.content) for s in sources):
            flags.append("source_injection_suspected")
            metrics.INJECTION_FLAGS.labels("source").inc()

        if not sources:
            citations: list[Citation] = []
            answer_text, insufficient = NO_EVIDENCE_ANSWER, True
            flags.append("no_relevant_sources")
        else:
            gen_started = time.perf_counter()
            result = await self._chat.complete_json(
                system=prompts.ANSWER_SYSTEM_PROMPT,
                user=prompts.build_answer_prompt(
                    question,
                    [
                        prompts.PromptSource(
                            source_id=s.source_id,
                            title=s.chunk.document_title,
                            content=s.chunk.content,
                            pages=pages_label(s.chunk.page_start, s.chunk.page_end),
                            section=s.chunk.heading,
                        )
                        for s in sources
                    ],
                ),
                schema_name="grounded_answer",
                schema=prompts.ANSWER_SCHEMA,
                max_output_tokens=self._max_output_tokens,
            )
            gen_elapsed = time.perf_counter() - gen_started
            timings["generation"] = round(gen_elapsed * 1000, 2)
            metrics.RAG_STAGE_LATENCY.labels("generation").observe(gen_elapsed)
            usage.append(result.usage)
            metrics.record_tokens(result.usage, kind="generation")
            answer_text, citations, insufficient = self._verify(result.data, sources, flags)

        # Tokens are recorded by the stage that spent them; cost is recorded once, here,
        # for every model the request used (embedding, rewrite, rerank, generation).
        cost = self._costs.total(usage)
        for item in usage:
            metrics.record_cost(item.model, self._costs.cost(item))
        total_ms = round((time.perf_counter() - started) * 1000, 2)
        timings["total"] = total_ms
        metrics.RAG_ANSWERS.labels("insufficient" if insufficient else "answered").inc()

        answer = Answer(
            answer=answer_text,
            citations=citations,
            insufficient_evidence=insufficient,
            usage=usage,
            cost_usd=cost,
            latency_ms=timings,
            prompt_version=prompts.PROMPT_VERSION,
            retrieved=retrieval.chunks,
            flags=flags,
        )
        await self._log(principal, question, answer, request_id)
        log.info(
            "rag.answer",
            insufficient_evidence=insufficient,
            citations=len(citations),
            candidates=retrieval.candidates,
            cost_usd=cost,
            latency_ms=total_ms,
            flags=flags,
        )
        return answer

    def _verify(
        self, data: dict[str, object], sources: list[ContextSource], flags: list[str]
    ) -> tuple[str, list[Citation], bool]:
        by_id = {s.source_id: s for s in sources}
        text = str(data.get("answer", "")).strip()
        declared = data.get("citations", [])
        declared_ids = [str(c) for c in declared] if isinstance(declared, list) else []
        inline_ids = _INLINE_CITATION.findall(text)
        cited = list(dict.fromkeys([*inline_ids, *declared_ids]))  # ordered, unique
        invalid = [c for c in cited if c not in by_id]
        if invalid:
            flags.append("invalid_citations_removed")
            text = _INLINE_CITATION.sub(lambda m: m.group(0) if m[1] in by_id else "", text)
        valid = [c for c in cited if c in by_id]

        if bool(data.get("insufficient_evidence")):
            return text or NO_EVIDENCE_ANSWER, [], True
        if not valid or not text:
            flags.append("ungrounded_answer_suppressed")
            return UNGROUNDED_ANSWER, [], True

        citations = []
        for source_id in valid:
            chunk = by_id[source_id].chunk
            citations.append(
                Citation(
                    source_id=source_id,
                    chunk_id=chunk.chunk_id,
                    document_id=chunk.document_id,
                    document_title=chunk.document_title,
                    page_start=chunk.page_start,
                    page_end=chunk.page_end,
                    snippet=chunk.content[:300],
                    score=chunk.rerank_score
                    if chunk.rerank_score is not None
                    else chunk.fused_score,
                )
            )
        return text, citations, False

    async def _log(
        self, principal: Principal, question: str, answer: Answer, request_id: str | None
    ) -> None:
        chat_usage = [u for u in answer.usage if u.model != self._embedding_model]
        entry = QueryLogEntry(
            tenant_id=principal.tenant_id,
            user_id=principal.user_id,
            question=question,
            insufficient_evidence=answer.insufficient_evidence,
            prompt_tokens=sum(u.prompt_tokens for u in chat_usage),
            completion_tokens=sum(u.completion_tokens for u in chat_usage),
            embedding_tokens=sum(
                u.prompt_tokens for u in answer.usage if u.model == self._embedding_model
            ),
            cost_usd=answer.cost_usd,
            latency_ms=answer.latency_ms.get("total", 0.0),
            chat_model=self._chat.model,
            embedding_model=self._embedding_model,
            request_id=request_id,
            retrieved_chunk_ids=[str(c.chunk_id) for c in answer.retrieved],
        )
        try:
            async with self._uow_factory() as uow:
                await uow.query_logs.add(entry)
                await uow.commit()
        except Exception:  # auditing must not fail the user's request
            log.exception("rag.query_log_failed")
