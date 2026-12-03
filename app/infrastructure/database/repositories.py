"""PostgreSQL adapters: documents, chunks (pgvector + full-text search) and query logs."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime, timedelta
from types import TracebackType
from typing import Any, Self
from uuid import UUID

from sqlalchemy import Select, and_, delete, func, insert, literal, or_, select, text, update
from sqlalchemy.dialects.postgresql import array
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.sql.elements import ColumnElement

from app.domain.entities import (
    Chunk,
    Document,
    DocumentStatus,
    Principal,
    QueryLogEntry,
    RetrievedChunk,
    SearchFilters,
    Visibility,
)
from app.domain.ports import UsageSummaryRow
from app.infrastructure.database.models import ChunkRow, DocumentRow, QueryLogRow

_TERM = re.compile(r"[a-z0-9]+")
_MAX_QUERY_TERMS = 32
_INSERT_BATCH = 500


def acl_conditions(principal: Principal) -> list[ColumnElement[bool]]:
    """Document-level ACL as SQL. Mirrors ``Document.is_visible_to`` (tested for parity)."""
    conditions: list[ColumnElement[bool]] = [DocumentRow.tenant_id == principal.tenant_id]
    if principal.is_admin:
        return conditions
    visible: list[ColumnElement[bool]] = [
        DocumentRow.owner_id == principal.user_id,
        DocumentRow.visibility == Visibility.TENANT.value,
    ]
    if principal.groups:
        visible.append(
            and_(
                DocumentRow.visibility == Visibility.RESTRICTED.value,
                DocumentRow.allowed_groups.overlap(array(sorted(principal.groups))),
            )
        )
    conditions.append(or_(*visible))
    return conditions


def _filter_conditions(filters: SearchFilters) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    if filters.document_ids:
        conditions.append(DocumentRow.id.in_(filters.document_ids))
    if filters.tags:
        conditions.append(DocumentRow.tags.overlap(array(list(filters.tags))))
    if filters.content_types:
        conditions.append(DocumentRow.content_type.in_(filters.content_types))
    return conditions


def to_or_tsquery(query: str) -> str | None:
    """Build an OR tsquery from free text. Only [a-z0-9] terms survive, so user input can
    never inject tsquery operators. OR (not AND) favours recall; ts_rank orders by how many
    terms match and how often."""
    terms = list(dict.fromkeys(_TERM.findall(query.lower())))[:_MAX_QUERY_TERMS]
    return " | ".join(terms) if terms else None


def _to_document(row: DocumentRow) -> Document:
    return Document(
        id=row.id,
        tenant_id=row.tenant_id,
        owner_id=row.owner_id,
        title=row.title,
        filename=row.filename,
        content_type=row.content_type,
        size_bytes=row.size_bytes,
        sha256=row.sha256,
        storage_key=row.storage_key,
        visibility=Visibility(row.visibility),
        allowed_groups=list(row.allowed_groups or []),
        tags=list(row.tags or []),
        status=DocumentStatus(row.status),
        attempts=row.attempts,
        error=row.error,
        chunk_count=row.chunk_count,
        page_count=row.page_count,
        embedding_model=row.embedding_model,
        created_at=row.created_at,
        updated_at=row.updated_at,
        processed_at=row.processed_at,
    )


def _document_values(document: Document) -> dict[str, Any]:
    return {
        "tenant_id": document.tenant_id,
        "owner_id": document.owner_id,
        "title": document.title,
        "filename": document.filename,
        "content_type": document.content_type,
        "size_bytes": document.size_bytes,
        "sha256": document.sha256,
        "storage_key": document.storage_key,
        "visibility": document.visibility.value,
        "allowed_groups": document.allowed_groups,
        "tags": document.tags,
        "status": document.status.value,
        "attempts": document.attempts,
        "error": document.error,
        "chunk_count": document.chunk_count,
        "page_count": document.page_count,
        "embedding_model": document.embedding_model,
        "created_at": document.created_at,
        "updated_at": document.updated_at,
        "processed_at": document.processed_at,
    }


class SqlDocumentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def add(self, document: Document) -> None:
        await self._s.execute(
            insert(DocumentRow).values(id=document.id, **_document_values(document))
        )

    async def get(self, document_id: UUID, tenant_id: str) -> Document | None:
        row = await self._s.scalar(
            select(DocumentRow).where(
                DocumentRow.id == document_id, DocumentRow.tenant_id == tenant_id
            )
        )
        return _to_document(row) if row else None

    async def get_by_sha256(self, tenant_id: str, sha256: str) -> Document | None:
        row = await self._s.scalar(
            select(DocumentRow).where(
                DocumentRow.tenant_id == tenant_id, DocumentRow.sha256 == sha256
            )
        )
        return _to_document(row) if row else None

    async def list_visible(
        self, principal: Principal, *, status: DocumentStatus | None, limit: int, offset: int
    ) -> list[Document]:
        stmt = select(DocumentRow).where(*acl_conditions(principal))
        if status is not None:
            stmt = stmt.where(DocumentRow.status == status.value)
        stmt = (
            stmt.order_by(DocumentRow.created_at.desc(), DocumentRow.id).limit(limit).offset(offset)
        )
        rows = (await self._s.scalars(stmt)).all()
        return [_to_document(r) for r in rows]

    async def save(self, document: Document) -> None:
        values = _document_values(document)
        if document.status is DocumentStatus.PENDING:
            values["available_at"] = func.now()
            values["locked_until"] = None
        await self._s.execute(
            update(DocumentRow).where(DocumentRow.id == document.id).values(**values)
        )

    async def delete(self, document_id: UUID) -> None:
        await self._s.execute(delete(DocumentRow).where(DocumentRow.id == document_id))

    async def list_created_before(
        self, cutoff: datetime, *, exclude_owner_ids: Sequence[str], limit: int
    ) -> list[Document]:
        stmt = select(DocumentRow).where(DocumentRow.created_at < cutoff)
        if exclude_owner_ids:
            stmt = stmt.where(DocumentRow.owner_id.not_in(list(exclude_owner_ids)))
        rows = (await self._s.scalars(stmt.order_by(DocumentRow.created_at).limit(limit))).all()
        return [_to_document(r) for r in rows]

    async def claim_next(self, *, max_attempts: int, lease_seconds: int) -> Document | None:
        # Jobs whose worker died after the final attempt would otherwise stay "processing".
        await self._s.execute(
            update(DocumentRow)
            .where(
                DocumentRow.status == DocumentStatus.PROCESSING.value,
                DocumentRow.locked_until < func.now(),
                DocumentRow.attempts >= max_attempts,
            )
            .values(
                status=DocumentStatus.FAILED.value,
                error="processing lease expired after the maximum number of attempts",
                locked_until=None,
                updated_at=func.now(),
            )
        )
        runnable = or_(
            and_(
                DocumentRow.status == DocumentStatus.PENDING.value,
                DocumentRow.available_at <= func.now(),
            ),
            and_(
                DocumentRow.status == DocumentStatus.PROCESSING.value,
                DocumentRow.locked_until < func.now(),
            ),
        )
        candidate = (
            select(DocumentRow.id)
            .where(runnable, DocumentRow.attempts < max_attempts)
            .order_by(DocumentRow.available_at)
            .limit(1)
            .with_for_update(skip_locked=True)
            .scalar_subquery()
        )
        return await self._claim_where(DocumentRow.id == candidate, lease_seconds)

    async def claim(
        self, document_id: UUID, *, max_attempts: int, lease_seconds: int
    ) -> Document | None:
        candidate = (
            select(DocumentRow.id)
            .where(
                DocumentRow.id == document_id,
                DocumentRow.status == DocumentStatus.PENDING.value,
                DocumentRow.attempts < max_attempts,
            )
            .with_for_update(skip_locked=True)
            .scalar_subquery()
        )
        return await self._claim_where(DocumentRow.id == candidate, lease_seconds)

    async def _claim_where(
        self, condition: ColumnElement[bool], lease_seconds: int
    ) -> Document | None:
        stmt = (
            update(DocumentRow)
            .where(condition)
            .values(
                status=DocumentStatus.PROCESSING.value,
                attempts=DocumentRow.attempts + 1,
                locked_until=func.now() + timedelta(seconds=lease_seconds),
                updated_at=func.now(),
            )
            .returning(DocumentRow)
            .execution_options(synchronize_session=False)
        )
        row = (await self._s.execute(stmt)).scalars().first()
        return _to_document(row) if row else None

    async def schedule_retry(self, document_id: UUID, *, error: str, delay_seconds: int) -> None:
        await self._s.execute(
            update(DocumentRow)
            .where(DocumentRow.id == document_id)
            .values(
                status=DocumentStatus.PENDING.value,
                error=error,
                available_at=func.now() + timedelta(seconds=delay_seconds),
                locked_until=None,
                updated_at=func.now(),
            )
        )


class SqlChunkRepository:
    def __init__(self, session: AsyncSession, *, ef_search: int, iterative_scan: bool) -> None:
        self._s = session
        self._ef_search = ef_search
        self._iterative_scan = iterative_scan

    async def replace_for_document(self, document_id: UUID, chunks: Sequence[Chunk]) -> None:
        await self._s.execute(delete(ChunkRow).where(ChunkRow.document_id == document_id))
        rows = [
            {
                "id": c.id,
                "document_id": c.document_id,
                "tenant_id": c.tenant_id,
                "chunk_index": c.chunk_index,
                "content": c.content,
                "token_count": c.token_count,
                "page_start": c.page_start,
                "page_end": c.page_end,
                "heading": c.heading,
                "metadata": c.metadata,
                "embedding": c.embedding,
                "embedding_model": c.embedding_model,
            }
            for c in chunks
        ]
        for start in range(0, len(rows), _INSERT_BATCH):
            await self._s.execute(insert(ChunkRow), rows[start : start + _INSERT_BATCH])

    async def list_for_document(self, document_id: UUID, *, limit: int, offset: int) -> list[Chunk]:
        rows = (
            await self._s.scalars(
                select(ChunkRow)
                .where(ChunkRow.document_id == document_id)
                .order_by(ChunkRow.chunk_index)
                .limit(limit)
                .offset(offset)
            )
        ).all()
        return [
            Chunk(
                id=r.id,
                document_id=r.document_id,
                tenant_id=r.tenant_id,
                chunk_index=r.chunk_index,
                content=r.content,
                token_count=r.token_count,
                embedding=[],  # not needed by callers; avoids shipping 1536 floats per row
                embedding_model=r.embedding_model,
                page_start=r.page_start,
                page_end=r.page_end,
                heading=r.heading,
                metadata=dict(r.chunk_metadata or {}),
            )
            for r in rows
        ]

    def _base(
        self,
        principal: Principal,
        embedding_model: str,
        filters: SearchFilters,
        similarity: ColumnElement[float],
        *extra: Any,
    ) -> Select[Any]:
        return (
            select(
                ChunkRow.id,
                ChunkRow.document_id,
                DocumentRow.title,
                ChunkRow.content,
                ChunkRow.chunk_index,
                ChunkRow.page_start,
                ChunkRow.page_end,
                ChunkRow.heading,
                similarity.label("similarity"),
                *extra,
            )
            .join(DocumentRow, DocumentRow.id == ChunkRow.document_id)
            .where(
                # tenant_id is denormalised on chunks so the planner can filter early
                ChunkRow.tenant_id == principal.tenant_id,
                ChunkRow.embedding_model == embedding_model,
                *acl_conditions(principal),
                *_filter_conditions(filters),
            )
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
        # HNSW is approximate and filters are applied after the index scan; iterative scans
        # (pgvector >= 0.8) keep scanning until LIMIT rows pass the filters.
        await self._s.execute(text(f"SET LOCAL hnsw.ef_search = {int(self._ef_search)}"))
        if self._iterative_scan:
            await self._s.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
        distance = ChunkRow.embedding.cosine_distance(list(query_embedding))
        stmt = (
            self._base(principal, embedding_model, filters, 1 - distance)
            .order_by(distance)
            .limit(limit)
        )
        rows = (await self._s.execute(stmt)).all()
        chunks = [self._to_retrieved(r, keyword_rank=None) for r in rows]
        # relaxed_order may return slightly out-of-order rows
        return sorted(chunks, key=lambda c: c.similarity or 0.0, reverse=True)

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
        tsquery_text = to_or_tsquery(query_text)
        if tsquery_text is None:
            return []
        tsquery = func.to_tsquery("english", literal(tsquery_text))
        rank = func.ts_rank(ChunkRow.content_tsv, tsquery, 1)  # 1 = normalise by log(length)
        similarity = 1 - ChunkRow.embedding.cosine_distance(list(query_embedding))
        stmt = (
            self._base(principal, embedding_model, filters, similarity, rank.label("rank"))
            .where(ChunkRow.content_tsv.op("@@")(tsquery))
            .order_by(rank.desc())
            .limit(limit)
        )
        rows = (await self._s.execute(stmt)).all()
        return [self._to_retrieved(r, keyword_rank=float(r.rank)) for r in rows]

    @staticmethod
    def _to_retrieved(row: Any, *, keyword_rank: float | None) -> RetrievedChunk:
        return RetrievedChunk(
            chunk_id=row.id,
            document_id=row.document_id,
            document_title=row.title,
            content=row.content,
            chunk_index=row.chunk_index,
            page_start=row.page_start,
            page_end=row.page_end,
            heading=row.heading,
            similarity=float(row.similarity),
            keyword_rank=keyword_rank,
        )

    async def embedding_dimensions(self) -> int | None:
        value = await self._s.scalar(
            text(
                "SELECT atttypmod FROM pg_attribute "
                "WHERE attrelid = 'chunks'::regclass AND attname = 'embedding'"
            )
        )
        return int(value) if value and value > 0 else None


class SqlQueryLogRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._s = session

    async def add(self, entry: QueryLogEntry) -> None:
        await self._s.execute(
            insert(QueryLogRow).values(
                id=entry.id,
                tenant_id=entry.tenant_id,
                user_id=entry.user_id,
                question=entry.question,
                insufficient_evidence=entry.insufficient_evidence,
                prompt_tokens=entry.prompt_tokens,
                completion_tokens=entry.completion_tokens,
                embedding_tokens=entry.embedding_tokens,
                cost_usd=entry.cost_usd,
                latency_ms=entry.latency_ms,
                chat_model=entry.chat_model,
                embedding_model=entry.embedding_model,
                request_id=entry.request_id,
                retrieved_chunk_ids=entry.retrieved_chunk_ids,
                created_at=entry.created_at,
            )
        )

    async def usage_summary(
        self, *, tenant_id: str, user_id: str | None, since: datetime, until: datetime
    ) -> list[UsageSummaryRow]:
        day = func.to_char(func.date_trunc("day", QueryLogRow.created_at), "YYYY-MM-DD")
        stmt = (
            select(
                day.label("day"),
                QueryLogRow.chat_model,
                func.count().label("queries"),
                func.sum(QueryLogRow.prompt_tokens).label("prompt_tokens"),
                func.sum(QueryLogRow.completion_tokens).label("completion_tokens"),
                func.sum(QueryLogRow.embedding_tokens).label("embedding_tokens"),
                func.sum(QueryLogRow.cost_usd).label("cost_usd"),
                func.avg(QueryLogRow.latency_ms).label("avg_latency_ms"),
                func.count().filter(QueryLogRow.insufficient_evidence).label("insufficient"),
            )
            .where(
                QueryLogRow.tenant_id == tenant_id,
                QueryLogRow.created_at >= since,
                QueryLogRow.created_at < until,
            )
            .group_by(day, QueryLogRow.chat_model)
            .order_by(day)
        )
        if user_id is not None:
            stmt = stmt.where(QueryLogRow.user_id == user_id)
        rows = (await self._s.execute(stmt)).all()
        return [
            UsageSummaryRow(
                day=r.day,
                chat_model=r.chat_model,
                queries=int(r.queries),
                prompt_tokens=int(r.prompt_tokens or 0),
                completion_tokens=int(r.completion_tokens or 0),
                embedding_tokens=int(r.embedding_tokens or 0),
                cost_usd=round(float(r.cost_usd or 0.0), 6),
                avg_latency_ms=round(float(r.avg_latency_ms or 0.0), 2),
                insufficient_evidence=int(r.insufficient),
            )
            for r in rows
        ]


class SqlUnitOfWork:
    documents: SqlDocumentRepository
    chunks: SqlChunkRepository
    query_logs: SqlQueryLogRepository

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        ef_search: int,
        iterative_scan: bool,
    ) -> None:
        self._factory = session_factory
        self._ef_search = ef_search
        self._iterative_scan = iterative_scan

    async def __aenter__(self) -> Self:
        self._session = self._factory()
        self.documents = SqlDocumentRepository(self._session)
        self.chunks = SqlChunkRepository(
            self._session, ef_search=self._ef_search, iterative_scan=self._iterative_scan
        )
        self.query_logs = SqlQueryLogRepository(self._session)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if exc_type is not None:
            await self._session.rollback()
        await self._session.close()

    async def commit(self) -> None:
        await self._session.commit()

    async def rollback(self) -> None:
        await self._session.rollback()
