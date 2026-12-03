"""HTTP request/response contracts (Pydantic). Kept separate from domain entities so the
public API can evolve independently from internal models."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import SearchMode
from app.domain.entities import (
    Answer,
    Chunk,
    Document,
    DocumentStatus,
    RetrievedChunk,
    SearchFilters,
    Visibility,
)


class DocumentOut(BaseModel):
    id: UUID
    title: str
    filename: str
    content_type: str
    size_bytes: int
    status: DocumentStatus
    visibility: Visibility
    allowed_groups: list[str]
    tags: list[str]
    owner_id: str
    chunk_count: int
    page_count: int | None
    embedding_model: str | None
    error: str | None
    attempts: int
    created_at: datetime
    updated_at: datetime
    processed_at: datetime | None

    @classmethod
    def of(cls, d: Document) -> DocumentOut:
        return cls(
            id=d.id,
            title=d.title,
            filename=d.filename,
            content_type=d.content_type,
            size_bytes=d.size_bytes,
            status=d.status,
            visibility=d.visibility,
            allowed_groups=d.allowed_groups,
            tags=d.tags,
            owner_id=d.owner_id,
            chunk_count=d.chunk_count,
            page_count=d.page_count,
            embedding_model=d.embedding_model,
            error=d.error,
            attempts=d.attempts,
            created_at=d.created_at,
            updated_at=d.updated_at,
            processed_at=d.processed_at,
        )


class DocumentList(BaseModel):
    items: list[DocumentOut]
    limit: int
    offset: int


class ChunkOut(BaseModel):
    id: UUID
    chunk_index: int
    content: str
    token_count: int
    page_start: int | None
    page_end: int | None
    heading: str | None
    embedding_model: str

    @classmethod
    def of(cls, c: Chunk) -> ChunkOut:
        return cls(
            id=c.id,
            chunk_index=c.chunk_index,
            content=c.content,
            token_count=c.token_count,
            page_start=c.page_start,
            page_end=c.page_end,
            heading=c.heading,
            embedding_model=c.embedding_model,
        )


class FiltersIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_ids: list[UUID] = Field(default_factory=list, max_length=100)
    tags: list[str] = Field(default_factory=list, max_length=20)
    content_types: list[str] = Field(default_factory=list, max_length=10)

    def to_domain(self) -> SearchFilters:
        return SearchFilters(
            document_ids=tuple(self.document_ids),
            tags=tuple(t.lower() for t in self.tags),
            content_types=tuple(self.content_types),
        )


class _RetrievalParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    top_k: int | None = Field(default=None, ge=1, le=20)
    mode: SearchMode | None = None
    similarity_threshold: float | None = Field(default=None, ge=-1.0, le=1.0)
    rerank: bool | None = None
    rewrite: bool | None = None
    filters: FiltersIn = Field(default_factory=FiltersIn)


class SearchRequest(_RetrievalParams):
    query: str = Field(min_length=1, max_length=2000)


class SearchHit(BaseModel):
    chunk_id: UUID
    document_id: UUID
    document_title: str
    content: str
    chunk_index: int
    page_start: int | None
    page_end: int | None
    heading: str | None
    similarity: float | None
    keyword_rank: float | None
    fused_score: float
    rerank_score: float | None

    @classmethod
    def of(cls, c: RetrievedChunk) -> SearchHit:
        return cls(
            chunk_id=c.chunk_id,
            document_id=c.document_id,
            document_title=c.document_title,
            content=c.content,
            chunk_index=c.chunk_index,
            page_start=c.page_start,
            page_end=c.page_end,
            heading=c.heading,
            similarity=round(c.similarity, 4) if c.similarity is not None else None,
            keyword_rank=round(c.keyword_rank, 4) if c.keyword_rank is not None else None,
            fused_score=c.fused_score,
            rerank_score=c.rerank_score,
        )


class SearchResponse(BaseModel):
    query: str
    results: list[SearchHit]
    timings_ms: dict[str, float]


class QueryRequest(_RetrievalParams):
    question: str = Field(min_length=1, max_length=2000)
    include_retrieved: bool = False


class CitationOut(BaseModel):
    source_id: str
    document_id: UUID
    document_title: str
    chunk_id: UUID
    page_start: int | None
    page_end: int | None
    snippet: str
    score: float


class ModelUsage(BaseModel):
    model: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float


class UsageOut(BaseModel):
    total_tokens: int
    cost_usd: float
    by_model: list[ModelUsage]


class QueryResponse(BaseModel):
    answer: str
    insufficient_evidence: bool
    citations: list[CitationOut]
    usage: UsageOut
    latency_ms: dict[str, float]
    prompt_version: str
    flags: list[str]
    request_id: str | None
    retrieved: list[SearchHit] | None = None

    @classmethod
    def of(
        cls, a: Answer, *, costs: dict[str, float], request_id: str | None, include_retrieved: bool
    ) -> QueryResponse:
        by_model: dict[str, ModelUsage] = {}
        for u in a.usage:
            m = by_model.setdefault(
                u.model,
                ModelUsage(model=u.model, prompt_tokens=0, completion_tokens=0, cost_usd=0.0),
            )
            m.prompt_tokens += u.prompt_tokens
            m.completion_tokens += u.completion_tokens
        for model, item in by_model.items():
            item.cost_usd = round(costs.get(model, 0.0), 8)
        return cls(
            answer=a.answer,
            insufficient_evidence=a.insufficient_evidence,
            citations=[
                CitationOut(
                    source_id=c.source_id,
                    document_id=c.document_id,
                    document_title=c.document_title,
                    chunk_id=c.chunk_id,
                    page_start=c.page_start,
                    page_end=c.page_end,
                    snippet=c.snippet,
                    score=c.score,
                )
                for c in a.citations
            ],
            usage=UsageOut(
                total_tokens=sum(u.total_tokens for u in a.usage),
                cost_usd=a.cost_usd,
                by_model=list(by_model.values()),
            ),
            latency_ms=a.latency_ms,
            prompt_version=a.prompt_version,
            flags=a.flags,
            request_id=request_id,
            retrieved=[SearchHit.of(c) for c in a.retrieved] if include_retrieved else None,
        )


class UsageRow(BaseModel):
    day: str
    chat_model: str
    queries: int
    prompt_tokens: int
    completion_tokens: int
    embedding_tokens: int
    cost_usd: float
    avg_latency_ms: float
    insufficient_evidence: int


class UsageReport(BaseModel):
    scope: str
    since: datetime
    until: datetime
    rows: list[UsageRow]
    total_queries: int
    total_cost_usd: float


class ErrorBody(BaseModel):
    code: str
    message: str
    request_id: str | None = None


class ErrorResponse(BaseModel):
    error: ErrorBody


class ServiceInfo(BaseModel):
    version: str
    environment: str
    embedding_model: str
    chat_model: str
    offline_providers: bool
    search_modes: list[SearchMode]
    default_search_mode: SearchMode
    uploads_enabled: bool
    max_upload_mb: int
    uploads_private: bool = Field(description="Uploads are visible only to the uploader")
    upload_retention_hours: int | None = Field(description="Uploads are deleted after this")
    uploads_per_day: int | None = Field(description="Per-user daily upload limit")
    demo_auth_enabled: bool


class MeOut(BaseModel):
    user_id: str
    tenant_id: str
    roles: list[str]
    groups: list[str]
    can_upload: bool


class PersonaOut(BaseModel):
    id: str
    name: str
    title: str
    description: str
    roles: list[str]
    groups: list[str]


class DemoTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    persona: str = Field(min_length=1, max_length=50)


class DemoTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105 - OAuth 2 token type, not a secret
    expires_in: int
    persona: str
