"""Ports (hexagonal architecture): interfaces the application layer depends on.

Adapters live in ``app.infrastructure``. Protocols (structural typing) keep adapters free of
inheritance coupling; tests substitute in-memory/fake implementations.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from types import TracebackType
from typing import Any, Protocol, Self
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
)

# ----------------------------------------------------------------------------- AI providers


@dataclass(frozen=True, slots=True)
class EmbeddingResult:
    vectors: list[list[float]]
    usage: TokenUsage


class EmbeddingProvider(Protocol):
    @property
    def model(self) -> str: ...

    @property
    def dimensions(self) -> int: ...

    async def embed_documents(self, texts: Sequence[str]) -> EmbeddingResult: ...

    async def embed_query(self, text: str) -> EmbeddingResult: ...


@dataclass(frozen=True, slots=True)
class ChatResult:
    data: dict[str, Any]
    usage: TokenUsage


class ChatModel(Protocol):
    """An LLM that returns JSON conforming to a JSON Schema (structured output)."""

    @property
    def model(self) -> str: ...

    async def complete_json(
        self,
        *,
        system: str,
        user: str,
        schema_name: str,
        schema: dict[str, Any],
        max_output_tokens: int,
    ) -> ChatResult: ...


class Tokenizer(Protocol):
    def count(self, text: str) -> int: ...

    def split(self, text: str, max_tokens: int) -> list[str]:
        """Split text into pieces of at most ``max_tokens`` tokens."""
        ...


# ----------------------------------------------------------------------------- persistence


@dataclass(frozen=True, slots=True)
class UsageSummaryRow:
    day: str
    chat_model: str
    queries: int
    prompt_tokens: int
    completion_tokens: int
    embedding_tokens: int
    cost_usd: float
    avg_latency_ms: float
    insufficient_evidence: int


class DocumentRepository(Protocol):
    async def add(self, document: Document) -> None: ...

    async def get(self, document_id: UUID, tenant_id: str) -> Document | None: ...

    async def get_by_sha256(self, tenant_id: str, sha256: str) -> Document | None: ...

    async def list_visible(
        self,
        principal: Principal,
        *,
        status: DocumentStatus | None,
        limit: int,
        offset: int,
    ) -> list[Document]: ...

    async def save(self, document: Document) -> None: ...

    async def delete(self, document_id: UUID) -> None: ...

    async def list_created_before(
        self, cutoff: datetime, *, exclude_owner_ids: Sequence[str], limit: int
    ) -> list[Document]:
        """Documents of every tenant created before ``cutoff`` (retention sweeps)."""
        ...

    async def claim_next(self, *, max_attempts: int, lease_seconds: int) -> Document | None:
        """Atomically claim one runnable ingestion job (SKIP LOCKED semantics)."""
        ...

    async def claim(
        self, document_id: UUID, *, max_attempts: int, lease_seconds: int
    ) -> Document | None:
        """Claim a specific document if it is runnable."""
        ...

    async def schedule_retry(
        self, document_id: UUID, *, error: str, delay_seconds: int
    ) -> None: ...


class ChunkRepository(Protocol):
    """Chunk persistence plus vector / full-text search (the 'vector store')."""

    async def replace_for_document(self, document_id: UUID, chunks: Sequence[Chunk]) -> None: ...

    async def list_for_document(
        self, document_id: UUID, *, limit: int, offset: int
    ) -> list[Chunk]: ...

    async def semantic_search(
        self,
        principal: Principal,
        *,
        query_embedding: Sequence[float],
        embedding_model: str,
        filters: SearchFilters,
        limit: int,
    ) -> list[RetrievedChunk]: ...

    async def keyword_search(
        self,
        principal: Principal,
        *,
        query_text: str,
        query_embedding: Sequence[float],
        embedding_model: str,
        filters: SearchFilters,
        limit: int,
    ) -> list[RetrievedChunk]: ...

    async def embedding_dimensions(self) -> int | None: ...


class QueryLogRepository(Protocol):
    async def add(self, entry: QueryLogEntry) -> None: ...

    async def usage_summary(
        self, *, tenant_id: str, user_id: str | None, since: datetime, until: datetime
    ) -> list[UsageSummaryRow]: ...


class UnitOfWork(Protocol):
    """Transaction boundary. Repositories share one session; ``commit`` makes changes atomic."""

    @property
    def documents(self) -> DocumentRepository: ...

    @property
    def chunks(self) -> ChunkRepository: ...

    @property
    def query_logs(self) -> QueryLogRepository: ...

    async def __aenter__(self) -> Self: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...

    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...


class UnitOfWorkFactory(Protocol):
    def __call__(self) -> UnitOfWork: ...


# ----------------------------------------------------------------------------- other infra


class FileStorage(Protocol):
    async def save(self, key: str, data: bytes) -> None: ...

    async def load(self, key: str) -> bytes: ...

    async def delete(self, key: str) -> None: ...


class Cache(Protocol):
    async def get(self, key: str) -> bytes | None: ...

    async def set(self, key: str, value: bytes, ttl_seconds: int) -> None: ...


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: int


class RateLimiter(Protocol):
    async def hit(self, key: str, *, limit: int, window_seconds: int) -> RateLimitDecision: ...
