from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, File, Form, Query, UploadFile, status

from app.api.deps import ContainerDep, PrincipalDep, RateLimited, charge_upload_quotas
from app.api.schemas import ChunkOut, DocumentList, DocumentOut
from app.core.config import IngestionMode
from app.domain.entities import DocumentStatus, Visibility
from app.domain.errors import FileTooLargeError, PermissionDeniedError

router = APIRouter(prefix="/v1/documents", tags=["documents"])


def _csv(value: str | None) -> list[str]:
    return [v.strip() for v in (value or "").split(",") if v.strip()]


@router.post(
    "",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=DocumentOut,
    dependencies=[RateLimited],
    summary="Upload a PDF, DOCX, TXT or Markdown file for asynchronous ingestion",
)
async def upload_document(
    container: ContainerDep,
    principal: PrincipalDep,
    background: BackgroundTasks,
    file: Annotated[UploadFile, File()],
    title: Annotated[str | None, Form(max_length=300)] = None,
    visibility: Annotated[Visibility, Form()] = Visibility.TENANT,
    allowed_groups: Annotated[str | None, Form(description="Comma-separated group ids")] = None,
    tags: Annotated[str | None, Form(description="Comma-separated tags")] = None,
) -> DocumentOut:
    if not container.settings.uploads_enabled:
        raise PermissionDeniedError("uploads are disabled on this deployment")
    limit = container.settings.max_upload_bytes
    data = await file.read(limit + 1)  # never buffer more than the limit
    if len(data) > limit:
        raise FileTooLargeError(f"file exceeds the {container.settings.max_upload_mb} MB limit")
    if not principal.can_write:
        raise PermissionDeniedError("uploading documents requires the editor or admin role")
    if container.settings.uploads_force_private:
        visibility, allowed_groups = Visibility.PRIVATE, None
    await charge_upload_quotas(container, principal)
    document = await container.documents.upload(
        principal,
        filename=file.filename or "upload",
        data=data,
        title=title,
        visibility=visibility,
        allowed_groups=_csv(allowed_groups),
        tags=_csv(tags),
    )
    if container.settings.ingestion_mode is IngestionMode.INLINE:
        background.add_task(container.ingestion.process_document, document.id)
    return DocumentOut.of(document)


@router.get("", response_model=DocumentList, summary="List documents visible to the caller")
async def list_documents(
    container: ContainerDep,
    principal: PrincipalDep,
    status_filter: Annotated[DocumentStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DocumentList:
    items = await container.documents.list_visible(
        principal, status=status_filter, limit=limit, offset=offset
    )
    return DocumentList(items=[DocumentOut.of(d) for d in items], limit=limit, offset=offset)


@router.get(
    "/{document_id}", response_model=DocumentOut, summary="Get document metadata and status"
)
async def get_document(
    document_id: UUID, container: ContainerDep, principal: PrincipalDep
) -> DocumentOut:
    return DocumentOut.of(await container.documents.get(principal, document_id))


@router.get(
    "/{document_id}/chunks", response_model=list[ChunkOut], summary="Inspect a document's chunks"
)
async def list_chunks(
    document_id: UUID,
    container: ContainerDep,
    principal: PrincipalDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ChunkOut]:
    chunks = await container.documents.chunks(principal, document_id, limit=limit, offset=offset)
    return [ChunkOut.of(c) for c in chunks]


@router.delete(
    "/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a document and its chunks",
)
async def delete_document(
    document_id: UUID, container: ContainerDep, principal: PrincipalDep
) -> None:
    await container.documents.delete(principal, document_id)


@router.post(
    "/{document_id}/reprocess",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=DocumentOut,
    dependencies=[RateLimited],
    summary="Re-run ingestion (e.g. after changing chunking or embedding settings)",
)
async def reprocess_document(
    document_id: UUID,
    container: ContainerDep,
    principal: PrincipalDep,
    background: BackgroundTasks,
) -> DocumentOut:
    document = await container.documents.reprocess(principal, document_id)
    if container.settings.ingestion_mode is IngestionMode.INLINE:
        background.add_task(container.ingestion.process_document, document.id)
    return DocumentOut.of(document)
