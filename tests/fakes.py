"""In-memory adapters implementing the domain ports, plus deterministic AI fakes.

They make unit and API tests fast and hermetic. Their search semantics intentionally mirror
the SQL adapter (ACL, filters, model isolation), and the integration suite runs the same
scenarios against real PostgreSQL + pgvector.
"""

from __future__ import annotations

import copy
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from types import TracebackType
from typing import Any, Self
from uuid import UUID

from app.domain.entities import (
    Chunk,
    Document,
    DocumentStatus,
    Principal,
    QueryLogEntry,
    RetrievedChunk,
    SearchFilters,
    TokenUsage,
    utcnow,
)
from app.domain.errors import ProviderError
from app.domain.ports import ChatResult, EmbeddingResult, UsageSummaryRow


@dataclass
class _Store:
    documents: dict[UUID, Document] = field(default_factory=dict)
    available_at: dict[UUID, datetime] = field(default_factory=dict)
    locked_until: dict[UUID, datetime | None] = field(default_factory=dict)
    chunks: dict[UUID, list[Chunk]] = field(default_factory=dict)
    logs: list[QueryLogEntry] = field(default_factory=list)


def _matches(doc: Document, filters: SearchFilters) -> bool:
    if filters.document_ids and doc.id not in filters.document_ids:
        return False
    if filters.tags and not set(filters.tags) & set(doc.tags):
        return False
    return not (filters.content_types and doc.content_type not in filters.content_types)


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


_TERM = re.compile(r"[a-z0-9]+")


class MemoryDocumentRepository:
    def __init__(self, store: _Store) -> None:
        self._s = store

    async def add(self, document: Document) -> None:
        self._s.documents[document.id] = copy.deepcopy(document)
        self._s.available_at[document.id] = utcnow()

    async def get(self, document_id: UUID, tenant_id: str) -> Document | None:
        doc = self._s.documents.get(document_id)
        return copy.deepcopy(doc) if doc and doc.tenant_id == tenant_id else None

    async def get_by_sha256(self, tenant_id: str, sha256: str) -> Document | None:
        for doc in self._s.documents.values():
            if doc.tenant_id == tenant_id and doc.sha256 == sha256:
                return copy.deepcopy(doc)
        return None

    async def list_visible(
        self, principal: Principal, *, status: DocumentStatus | None, limit: int, offset: int
    ) -> list[Document]:
        docs = [
            d
            for d in self._s.documents.values()
            if d.is_visible_to(principal) and (status is None or d.status is status)
        ]
        docs.sort(key=lambda d: d.created_at, reverse=True)
        return [copy.deepcopy(d) for d in docs[offset : offset + limit]]

    async def save(self, document: Document) -> None:
        self._s.documents[document.id] = copy.deepcopy(document)
        if document.status is DocumentStatus.PENDING:
            self._s.available_at[document.id] = utcnow()

    async def delete(self, document_id: UUID) -> None:
        self._s.documents.pop(document_id, None)
        self._s.chunks.pop(document_id, None)

    def _runnable(self, doc: Document, max_attempts: int) -> bool:
        now = utcnow()
        if doc.attempts >= max_attempts:
            return False
        if doc.status is DocumentStatus.PENDING:
            return self._s.available_at.get(doc.id, now) <= now
        lock = self._s.locked_until.get(doc.id)
        return doc.status is DocumentStatus.PROCESSING and lock is not None and lock < now

    def _claim(self, doc: Document, lease_seconds: int) -> Document:
        doc.status = DocumentStatus.PROCESSING
        doc.attempts += 1
        self._s.locked_until[doc.id] = utcnow() + timedelta(seconds=lease_seconds)
        return copy.deepcopy(doc)

    async def claim_next(self, *, max_attempts: int, lease_seconds: int) -> Document | None:
        for doc in sorted(self._s.documents.values(), key=lambda d: self._s.available_at[d.id]):
            if self._runnable(doc, max_attempts):
                return self._claim(doc, lease_seconds)
        return None

    async def claim(
        self, document_id: UUID, *, max_attempts: int, lease_seconds: int
    ) -> Document | None:
        doc = self._s.documents.get(document_id)
        if doc and doc.status is DocumentStatus.PENDING and doc.attempts < max_attempts:
            return self._claim(doc, lease_seconds)
        return None

    async def schedule_retry(self, document_id: UUID, *, error: str, delay_seconds: int) -> None:
        doc = self._s.documents[document_id]
        doc.status = DocumentStatus.PENDING
        doc.error = error
        self._s.available_at[document_id] = utcnow() + timedelta(seconds=delay_seconds)
        self._s.locked_until[document_id] = None


class MemoryChunkRepository:
    def __init__(self, store: _Store, dimensions: int | None = None) -> None:
        self._s = store
        self._dimensions = dimensions

    async def replace_for_document(self, document_id: UUID, chunks: Sequence[Chunk]) -> None:
        self._s.chunks[document_id] = list(chunks)

    async def list_for_document(self, document_id: UUID, *, limit: int, offset: int) -> list[Chunk]:
        return sorted(self._s.chunks.get(document_id, []), key=lambda c: c.chunk_index)[
            offset : offset + limit
        ]

    def _candidates(
        self, principal: Principal, model: str, filters: SearchFilters
    ) -> list[tuple[Document, Chunk]]:
        out = []
        for doc_id, chunks in self._s.chunks.items():
            doc = self._s.documents.get(doc_id)
            if doc is None or not doc.is_visible_to(principal) or not _matches(doc, filters):
                continue
            out.extend((doc, c) for c in chunks if c.embedding_model == model)
        return out

    @staticmethod
    def _retrieved(doc: Document, c: Chunk, sim: float, rank: float | None) -> RetrievedChunk:
        return RetrievedChunk(
            chunk_id=c.id,
            document_id=doc.id,
            document_title=doc.title,
            content=c.content,
            chunk_index=c.chunk_index,
            page_start=c.page_start,
            page_end=c.page_end,
            heading=c.heading,
            similarity=sim,
            keyword_rank=rank,
        )

    async def semantic_search(
        self,
        principal: Principal,
        *,
        query_embedding: Sequence[float],
        embedding_model: str,
        filters: SearchFilters,
        limit: int,
    ) -> list[RetrievedChunk]:
        scored = [
            self._retrieved(d, c, _cosine(query_embedding, c.embedding), None)
            for d, c in self._candidates(principal, embedding_model, filters)
        ]
        scored.sort(key=lambda r: r.similarity or 0.0, reverse=True)
        return scored[:limit]

    async def keyword_search(
        self,
        principal: Principal,
        *,
        query_text: str,
        query_embedding: Sequence[float],
        embedding_model: str,
        filters: SearchFilters,
        limit: int,
    ) -> list[RetrievedChunk]:
        terms = set(_TERM.findall(query_text.lower()))
        hits = []
        for d, c in self._candidates(principal, embedding_model, filters):
            words = _TERM.findall(f"{c.heading or ''} {c.content}".lower())
            matched = sum(1 for w in words if w in terms)
            if matched:
                rank = matched / (1 + math.log(1 + len(words)))
                hits.append(self._retrieved(d, c, _cosine(query_embedding, c.embedding), rank))
        hits.sort(key=lambda r: r.keyword_rank or 0.0, reverse=True)
        return hits[:limit]

    async def embedding_dimensions(self) -> int | None:
        return self._dimensions


class MemoryQueryLogRepository:
    def __init__(self, store: _Store) -> None:
        self._s = store

    async def add(self, entry: QueryLogEntry) -> None:
        self._s.logs.append(entry)

    async def usage_summary(
        self, *, tenant_id: str, user_id: str | None, since: datetime, until: datetime
    ) -> list[UsageSummaryRow]:
        groups: dict[tuple[str, str], list[QueryLogEntry]] = {}
        for e in self._s.logs:
            if e.tenant_id != tenant_id or not since <= e.created_at < until:
                continue
            if user_id is not None and e.user_id != user_id:
                continue
            groups.setdefault((e.created_at.strftime("%Y-%m-%d"), e.chat_model), []).append(e)
        return [
            UsageSummaryRow(
                day=day,
                chat_model=model,
                queries=len(es),
                prompt_tokens=sum(e.prompt_tokens for e in es),
                completion_tokens=sum(e.completion_tokens for e in es),
                embedding_tokens=sum(e.embedding_tokens for e in es),
                cost_usd=round(sum(e.cost_usd for e in es), 6),
                avg_latency_ms=round(sum(e.latency_ms for e in es) / len(es), 2),
                insufficient_evidence=sum(1 for e in es if e.insufficient_evidence),
            )
            for (day, model), es in sorted(groups.items())
        ]


class MemoryUnitOfWork:
    def __init__(self, store: _Store) -> None:
        self.documents = MemoryDocumentRepository(store)
        self.chunks = MemoryChunkRepository(store)
        self.query_logs = MemoryQueryLogRepository(store)
        self.committed = False

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None

    async def commit(self) -> None:
        self.committed = True

    async def rollback(self) -> None:
        return None


class MemoryUnitOfWorkFactory:
    """Shares one store across units of work (no transactional rollback semantics)."""

    def __init__(self) -> None:
        self.store = _Store()

    def __call__(self) -> MemoryUnitOfWork:
        return MemoryUnitOfWork(self.store)


class MemoryStorage:
    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}

    async def save(self, key: str, data: bytes) -> None:
        self.blobs[key] = data

    async def load(self, key: str) -> bytes:
        try:
            return self.blobs[key]
        except KeyError as exc:
            raise FileNotFoundError(key) from exc

    async def delete(self, key: str) -> None:
        if key not in self.blobs:
            raise FileNotFoundError(key)
        del self.blobs[key]


class ScriptedChatModel:
    """Returns pre-scripted JSON payloads and records every prompt it receives."""

    def __init__(self, *responses: dict[str, Any] | Exception, model: str = "gpt-4.1-mini") -> None:
        self._responses = list(responses)
        self._model = model
        self.calls: list[dict[str, Any]] = []

    @property
    def model(self) -> str:
        return self._model

    async def complete_json(
        self,
        *,
        system: str,
        user: str,
        schema_name: str,
        schema: dict[str, Any],
        max_output_tokens: int,
    ) -> ChatResult:
        self.calls.append({"system": system, "user": user, "schema_name": schema_name})
        if not self._responses:
            raise AssertionError("ScriptedChatModel ran out of responses")
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return ChatResult(
            response, TokenUsage(self._model, prompt_tokens=1000, completion_tokens=100)
        )


class FlakyEmbeddingProvider:
    """Wraps a provider and fails the first ``failures`` document-embedding calls."""

    def __init__(self, inner: Any, failures: int) -> None:
        self._inner = inner
        self.failures = failures

    @property
    def model(self) -> str:
        return str(self._inner.model)

    @property
    def dimensions(self) -> int:
        return int(self._inner.dimensions)

    async def embed_documents(self, texts: Sequence[str]) -> EmbeddingResult:
        if self.failures > 0:
            self.failures -= 1
            raise ProviderError("simulated 503 from provider")
        result: EmbeddingResult = await self._inner.embed_documents(texts)
        return result

    async def embed_query(self, text: str) -> EmbeddingResult:
        result: EmbeddingResult = await self._inner.embed_query(text)
        return result
