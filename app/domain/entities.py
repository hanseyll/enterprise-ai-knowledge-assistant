"""Domain entities and value objects.

Plain dataclasses: no framework, ORM or provider types leak into the domain.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from app.domain.errors import InvalidStateTransitionError


def utcnow() -> datetime:
    return datetime.now(UTC)


class Role(StrEnum):
    VIEWER = "viewer"  # query + read visible documents
    EDITOR = "editor"  # + upload, manage own documents
    ADMIN = "admin"  # + manage every document in the tenant, tenant-wide usage


class Visibility(StrEnum):
    PRIVATE = "private"  # owner (and tenant admins) only
    TENANT = "tenant"  # everyone in the tenant
    RESTRICTED = "restricted"  # members of allowed_groups (plus owner and admins)


class DocumentStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


_TRANSITIONS: dict[DocumentStatus, frozenset[DocumentStatus]] = {
    DocumentStatus.PENDING: frozenset({DocumentStatus.PROCESSING}),
    # PROCESSING -> PENDING is a retry after a transient failure.
    DocumentStatus.PROCESSING: frozenset(
        {DocumentStatus.READY, DocumentStatus.FAILED, DocumentStatus.PENDING}
    ),
    DocumentStatus.READY: frozenset({DocumentStatus.PENDING}),  # reprocess
    DocumentStatus.FAILED: frozenset({DocumentStatus.PENDING}),  # reprocess
}


@dataclass(frozen=True, slots=True)
class Principal:
    """The authenticated caller. Built from a verified JWT, never from request bodies."""

    user_id: str
    tenant_id: str
    roles: frozenset[Role]
    groups: frozenset[str] = frozenset()

    @property
    def is_admin(self) -> bool:
        return Role.ADMIN in self.roles

    @property
    def can_write(self) -> bool:
        return bool({Role.EDITOR, Role.ADMIN} & self.roles)


@dataclass(slots=True)
class Document:
    tenant_id: str
    owner_id: str
    title: str
    filename: str
    content_type: str
    size_bytes: int
    sha256: str
    storage_key: str
    visibility: Visibility = Visibility.TENANT
    allowed_groups: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    status: DocumentStatus = DocumentStatus.PENDING
    id: UUID = field(default_factory=uuid4)
    attempts: int = 0
    error: str | None = None
    chunk_count: int = 0
    page_count: int | None = None
    embedding_model: str | None = None
    created_at: datetime = field(default_factory=utcnow)
    updated_at: datetime = field(default_factory=utcnow)
    processed_at: datetime | None = None

    def transition_to(self, target: DocumentStatus) -> None:
        if target not in _TRANSITIONS[self.status]:
            raise InvalidStateTransitionError(
                f"document {self.id}: cannot move from {self.status} to {target}"
            )
        self.status = target
        self.updated_at = utcnow()

    def is_visible_to(self, principal: Principal) -> bool:
        """Document-level ACL. Mirrors the SQL filter used during retrieval."""
        if self.tenant_id != principal.tenant_id:
            return False
        if principal.is_admin or self.owner_id == principal.user_id:
            return True
        if self.visibility is Visibility.TENANT:
            return True
        if self.visibility is Visibility.RESTRICTED:
            return bool(set(self.allowed_groups) & principal.groups)
        return False

    def is_manageable_by(self, principal: Principal) -> bool:
        if self.tenant_id != principal.tenant_id:
            return False
        return principal.is_admin or (principal.can_write and self.owner_id == principal.user_id)


@dataclass(slots=True)
class Chunk:
    document_id: UUID
    tenant_id: str
    chunk_index: int
    content: str
    token_count: int
    embedding: list[float]
    embedding_model: str
    page_start: int | None = None
    page_end: int | None = None
    heading: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    id: UUID = field(default_factory=uuid4)


@dataclass(frozen=True, slots=True)
class SearchFilters:
    document_ids: tuple[UUID, ...] = ()
    tags: tuple[str, ...] = ()  # match documents having ANY of these tags
    content_types: tuple[str, ...] = ()


@dataclass(slots=True)
class RetrievedChunk:
    chunk_id: UUID
    document_id: UUID
    document_title: str
    content: str
    chunk_index: int
    page_start: int | None
    page_end: int | None
    heading: str | None
    similarity: float | None = None  # cosine similarity in [-1, 1]
    keyword_rank: float | None = None  # ts_rank_cd score
    fused_score: float = 0.0
    rerank_score: float | None = None


@dataclass(frozen=True, slots=True)
class TokenUsage:
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


@dataclass(frozen=True, slots=True)
class Citation:
    source_id: str  # "S1", "S2", ... as shown to the model
    chunk_id: UUID
    document_id: UUID
    document_title: str
    page_start: int | None
    page_end: int | None
    snippet: str
    score: float


@dataclass(slots=True)
class Answer:
    answer: str
    citations: list[Citation]
    insufficient_evidence: bool
    usage: list[TokenUsage]
    cost_usd: float
    latency_ms: dict[str, float]
    prompt_version: str
    retrieved: list[RetrievedChunk] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)


@dataclass(slots=True)
class QueryLogEntry:
    tenant_id: str
    user_id: str
    question: str
    insufficient_evidence: bool
    prompt_tokens: int
    completion_tokens: int
    embedding_tokens: int
    cost_usd: float
    latency_ms: float
    chat_model: str
    embedding_model: str
    request_id: str | None
    retrieved_chunk_ids: list[str] = field(default_factory=list)
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=utcnow)
