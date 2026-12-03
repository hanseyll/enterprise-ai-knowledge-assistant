"""Ingestion use case: extract -> normalize -> chunk -> embed -> persist.

Jobs are claimed from the ``documents`` table (status machine + lease), so the queue and the
data share one transaction log: an upload either commits both the row and its job, or
neither. See docs/adr/0003-postgres-job-queue.md.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

import structlog

from app.application.processing.chunker import Chunker
from app.application.processing.normalizer import normalize
from app.core import metrics
from app.domain.entities import Chunk, Document, DocumentStatus, utcnow
from app.domain.errors import ExtractionError, ProviderError
from app.domain.ports import EmbeddingProvider, FileStorage, UnitOfWorkFactory
from app.domain.text import ExtractedText, TextExtractor

log = structlog.get_logger(__name__)


def embedding_input(title: str, heading: str | None, content: str) -> str:
    """Contextual chunk header: prepend document title and section to the embedded text.

    Chunks like "It must be approved within 5 days." are ambiguous in isolation; the header
    lets the vector carry the document/section context. Only the raw content is stored and
    shown as the citation snippet.
    """
    header = title if not heading else f"{title} > {heading}"
    return f"{header}\n\n{content}"


@dataclass(frozen=True, slots=True)
class IngestionOutcome:
    document_id: UUID
    status: DocumentStatus
    chunk_count: int = 0
    error: str | None = None


class IngestionService:
    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        storage: FileStorage,
        embedder: EmbeddingProvider,
        chunker: Chunker,
        extractor_for: Callable[[str], TextExtractor],
        max_attempts: int,
        lease_seconds: int,
    ) -> None:
        self._uow_factory = uow_factory
        self._storage = storage
        self._embedder = embedder
        self._chunker = chunker
        self._extractor_for = extractor_for
        self._max_attempts = max_attempts
        self._lease_seconds = lease_seconds

    async def process_next(self) -> IngestionOutcome | None:
        """Claim and process one runnable job. Returns None when the queue is empty."""
        async with self._uow_factory() as uow:
            document = await uow.documents.claim_next(
                max_attempts=self._max_attempts, lease_seconds=self._lease_seconds
            )
            await uow.commit()
        if document is None:
            return None
        return await self._process(document)

    async def process_document(self, document_id: UUID) -> IngestionOutcome | None:
        async with self._uow_factory() as uow:
            document = await uow.documents.claim(
                document_id, max_attempts=self._max_attempts, lease_seconds=self._lease_seconds
            )
            await uow.commit()
        if document is None:
            return None
        return await self._process(document)

    async def _process(self, document: Document) -> IngestionOutcome:
        bound = log.bind(document_id=str(document.id), attempt=document.attempts)
        started = time.perf_counter()
        try:
            data = await self._storage.load(document.storage_key)
            extracted = normalize(self._extractor_for(document.content_type).extract(data))
            if not extracted.blocks:
                raise ExtractionError("document has no text after normalization")
            chunks = await self._build_chunks(document, extracted)
        except ExtractionError as exc:  # permanent: retrying cannot help
            return await self._fail(document, str(exc), bound)
        except FileNotFoundError:  # e.g. an ephemeral disk was reset; also permanent
            return await self._fail(document, "the stored file is missing; upload it again", bound)
        except ProviderError as exc:  # transient: retry with backoff
            return await self._retry_or_fail(document, str(exc), bound)
        except Exception as exc:
            bound.exception("ingestion.unexpected_error")
            return await self._retry_or_fail(
                document, f"internal error: {type(exc).__name__}", bound
            )

        async with self._uow_factory() as uow:
            current = await uow.documents.get(document.id, document.tenant_id)
            if current is None:  # deleted while processing
                return IngestionOutcome(document.id, DocumentStatus.FAILED, error="deleted")
            await uow.chunks.replace_for_document(document.id, chunks)
            current.transition_to(DocumentStatus.READY)
            current.chunk_count = len(chunks)
            current.page_count = extracted.page_count
            current.embedding_model = self._embedder.model
            current.error = None
            current.processed_at = utcnow()
            await uow.documents.save(current)
            await uow.commit()
        elapsed = time.perf_counter() - started
        metrics.INGESTION_DOCUMENTS.labels(status="ready").inc()
        metrics.INGESTION_SECONDS.observe(elapsed)
        bound.info("ingestion.ready", chunks=len(chunks), seconds=round(elapsed, 3))
        return IngestionOutcome(document.id, DocumentStatus.READY, chunk_count=len(chunks))

    async def _build_chunks(self, document: Document, extracted: ExtractedText) -> list[Chunk]:
        drafts = self._chunker.chunk(extracted)
        if not drafts:
            raise ExtractionError("document produced no chunks")
        inputs = [embedding_input(document.title, d.heading, d.content) for d in drafts]
        result = await self._embedder.embed_documents(inputs)
        metrics.record_tokens(result.usage, kind="ingestion_embedding")
        return [
            Chunk(
                document_id=document.id,
                tenant_id=document.tenant_id,
                chunk_index=draft.index,
                content=draft.content,
                token_count=draft.token_count,
                embedding=vector,
                embedding_model=self._embedder.model,
                page_start=draft.page_start,
                page_end=draft.page_end,
                heading=draft.heading,
                metadata={"filename": document.filename},
            )
            for draft, vector in zip(drafts, result.vectors, strict=True)
        ]

    async def _fail(
        self, document: Document, error: str, bound: structlog.BoundLogger
    ) -> IngestionOutcome:
        async with self._uow_factory() as uow:
            current = await uow.documents.get(document.id, document.tenant_id)
            if current is not None and current.status is DocumentStatus.PROCESSING:
                current.transition_to(DocumentStatus.FAILED)
                current.error = error[:1000]
                await uow.documents.save(current)
                await uow.commit()
        metrics.INGESTION_DOCUMENTS.labels(status="failed").inc()
        bound.warning("ingestion.failed", error=error)
        return IngestionOutcome(document.id, DocumentStatus.FAILED, error=error)

    async def _retry_or_fail(
        self, document: Document, error: str, bound: structlog.BoundLogger
    ) -> IngestionOutcome:
        if document.attempts >= self._max_attempts:
            return await self._fail(
                document, f"{error} (after {document.attempts} attempts)", bound
            )
        delay = min(300, 5 * 2 ** (document.attempts - 1))  # 5s, 10s, 20s, ... capped
        async with self._uow_factory() as uow:
            await uow.documents.schedule_retry(document.id, error=error[:1000], delay_seconds=delay)
            await uow.commit()
        metrics.INGESTION_DOCUMENTS.labels(status="retry").inc()
        bound.warning("ingestion.retry_scheduled", error=error, delay_seconds=delay)
        return IngestionOutcome(document.id, DocumentStatus.PENDING, error=error)
