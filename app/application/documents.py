"""Document management use cases. Every operation is authorized against the Principal."""

from __future__ import annotations

import contextlib
import hashlib
from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

import structlog

from app.application.processing.validation import validate_upload
from app.domain.entities import Chunk, Document, DocumentStatus, Principal, Visibility
from app.domain.errors import (
    DuplicateDocumentError,
    InvalidStateTransitionError,
    NotFoundError,
    PermissionDeniedError,
    ValidationFailedError,
)
from app.domain.ports import DocumentRepository, FileStorage, UnitOfWorkFactory

log = structlog.get_logger(__name__)


class DocumentService:
    def __init__(
        self, *, uow_factory: UnitOfWorkFactory, storage: FileStorage, max_upload_bytes: int
    ) -> None:
        self._uow_factory = uow_factory
        self._storage = storage
        self._max_upload_bytes = max_upload_bytes

    async def upload(
        self,
        principal: Principal,
        *,
        filename: str,
        data: bytes,
        title: str | None,
        visibility: Visibility,
        allowed_groups: Sequence[str],
        tags: Sequence[str],
    ) -> Document:
        if not principal.can_write:
            raise PermissionDeniedError("uploading documents requires the editor or admin role")
        if visibility is Visibility.RESTRICTED and not allowed_groups:
            raise ValidationFailedError("restricted documents need at least one allowed group")
        validated = validate_upload(filename, data, max_bytes=self._max_upload_bytes)
        sha256 = hashlib.sha256(data).hexdigest()

        async with self._uow_factory() as uow:
            existing = await uow.documents.get_by_sha256(principal.tenant_id, sha256)
            if existing is not None:
                raise DuplicateDocumentError(
                    "an identical document already exists in this tenant", str(existing.id)
                )
            document = Document(
                tenant_id=principal.tenant_id,
                owner_id=principal.user_id,
                title=(title or validated.filename.rsplit(".", 1)[0]).strip()[:300],
                filename=validated.filename,
                content_type=validated.content_type,
                size_bytes=validated.size_bytes,
                sha256=sha256,
                storage_key="",
                visibility=visibility,
                allowed_groups=sorted({g.strip() for g in allowed_groups if g.strip()}),
                tags=sorted({t.strip().lower() for t in tags if t.strip()}),
            )
            document.storage_key = f"{principal.tenant_id}/{document.id}{validated.extension}"
            # Write the blob first: an orphaned file is harmless, a row without its file is not.
            await self._storage.save(document.storage_key, data)
            await uow.documents.add(document)
            await uow.commit()
        log.info("document.uploaded", document_id=str(document.id), size=document.size_bytes)
        return document

    async def get(self, principal: Principal, document_id: UUID) -> Document:
        async with self._uow_factory() as uow:
            document = await uow.documents.get(document_id, principal.tenant_id)
        if document is None or not document.is_visible_to(principal):
            raise NotFoundError("document not found")
        return document

    async def list_visible(
        self,
        principal: Principal,
        *,
        status: DocumentStatus | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Document]:
        async with self._uow_factory() as uow:
            return await uow.documents.list_visible(
                principal, status=status, limit=limit, offset=offset
            )

    async def chunks(
        self, principal: Principal, document_id: UUID, *, limit: int, offset: int
    ) -> list[Chunk]:
        await self.get(principal, document_id)  # authorization
        async with self._uow_factory() as uow:
            return await uow.chunks.list_for_document(document_id, limit=limit, offset=offset)

    async def delete(self, principal: Principal, document_id: UUID) -> None:
        async with self._uow_factory() as uow:
            document = await self._manageable(uow.documents, principal, document_id)
            await uow.documents.delete(document.id)  # chunks cascade
            await uow.commit()
        with contextlib.suppress(FileNotFoundError):
            await self._storage.delete(document.storage_key)
        log.info("document.deleted", document_id=str(document_id))

    async def purge_created_before(
        self, cutoff: datetime, *, keep_owner_ids: Sequence[str] = (), batch_size: int = 100
    ) -> int:
        """Retention: delete documents (rows, chunks, stored files) created before
        ``cutoff`` in every tenant, except those owned by ``keep_owner_ids``. A system
        operation, so it takes no principal; never expose it through the API."""
        purged = 0
        while True:
            async with self._uow_factory() as uow:
                batch = await uow.documents.list_created_before(
                    cutoff, exclude_owner_ids=keep_owner_ids, limit=batch_size
                )
                for document in batch:
                    await uow.documents.delete(document.id)
                await uow.commit()
            for document in batch:
                with contextlib.suppress(FileNotFoundError):
                    await self._storage.delete(document.storage_key)
            purged += len(batch)
            if len(batch) < batch_size:
                break
        if purged:
            log.info("documents.purged", count=purged, cutoff=cutoff.isoformat())
        return purged

    async def reprocess(self, principal: Principal, document_id: UUID) -> Document:
        async with self._uow_factory() as uow:
            document = await self._manageable(uow.documents, principal, document_id)
            try:
                document.transition_to(DocumentStatus.PENDING)
            except InvalidStateTransitionError as exc:
                raise InvalidStateTransitionError(
                    "document is already queued or being processed"
                ) from exc
            document.attempts = 0
            document.error = None
            await uow.documents.save(document)
            await uow.commit()
        return document

    @staticmethod
    async def _manageable(
        documents: DocumentRepository, principal: Principal, document_id: UUID
    ) -> Document:
        document = await documents.get(document_id, principal.tenant_id)
        if document is None or not document.is_visible_to(principal):
            raise NotFoundError("document not found")
        if not document.is_manageable_by(principal):
            raise PermissionDeniedError("only the owner or a tenant admin can modify this document")
        return document
