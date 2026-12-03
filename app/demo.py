"""Public-demo support: server-defined personas and the sample-corpus seed.

Personas exist so a visitor can *see* document-level access control: the same question
gives a different answer depending on who asks. Their identities are fixed here, so a
visitor can choose a persona but never choose claims (roles, groups, tenant).
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

import structlog

from app.container import Container
from app.core.config import IngestionMode
from app.domain.entities import DocumentStatus, Principal, Role, Visibility
from app.domain.errors import DomainError, DuplicateDocumentError

log = structlog.get_logger(__name__)

SEED_OWNER_ID = "knowledge-team"
SEED_TAG = "sample"


@dataclass(frozen=True, slots=True)
class Persona:
    id: str
    name: str
    title: str
    description: str
    roles: tuple[Role, ...]
    groups: tuple[str, ...]


PERSONAS: tuple[Persona, ...] = (
    Persona(
        id="alice",
        name="Alice Moreno",
        title="People Ops · Editor",
        description="Can upload documents. Not in the sales group, so pricing is hidden.",
        roles=(Role.EDITOR,),
        groups=("hr",),
    ),
    Persona(
        id="bob",
        name="Bob Chen",
        title="Finance · Viewer",
        description="Read-only. Finance group: sees company-wide documents, not pricing.",
        roles=(Role.VIEWER,),
        groups=("finance",),
    ),
    Persona(
        id="carol",
        name="Carol Diaz",
        title="Sales · Viewer",
        description="Read-only. Sales group: the only persona that can read the price list.",
        roles=(Role.VIEWER,),
        groups=("sales",),
    ),
)

_BY_ID = {p.id: p for p in PERSONAS}

# Documents restricted to a group when seeded (filename -> groups).
RESTRICTED_SEED_DOCUMENTS: dict[str, tuple[str, ...]] = {
    "product_pricing_2026.md": ("sales",),
}


_ACRONYMS = {"it": "IT", "faq": "FAQ", "hr": "HR"}


def get_persona(persona_id: str) -> Persona | None:
    return _BY_ID.get(persona_id)


def title_from_filename(stem: str) -> str:
    """``it_support_faq`` -> ``IT Support FAQ``."""
    return " ".join(_ACRONYMS.get(w, w.capitalize()) for w in stem.split("_") if w)


async def seed_sample_corpus(container: Container) -> int:
    """Upload every sample document into the demo tenant once. Returns how many were new.

    Idempotent: documents already present (same SHA-256 in the tenant) are skipped; ones
    that failed are queued again, and in inline mode unfinished ones are processed now.
    """
    settings = container.settings
    corpus = settings.demo_corpus_dir
    if not corpus.is_dir():
        log.warning("demo.seed_skipped", reason="corpus directory not found", path=str(corpus))
        return 0
    owner = Principal(
        user_id=SEED_OWNER_ID,
        tenant_id=settings.demo_tenant_id,
        roles=frozenset({Role.EDITOR}),
    )
    created = 0
    for path in sorted(p for p in corpus.iterdir() if p.is_file()):
        groups = RESTRICTED_SEED_DOCUMENTS.get(path.name, ())
        try:
            document = await container.documents.upload(
                owner,
                filename=path.name,
                data=path.read_bytes(),
                title=title_from_filename(path.stem),
                visibility=Visibility.RESTRICTED if groups else Visibility.TENANT,
                allowed_groups=groups,
                tags=(SEED_TAG,),
            )
            document_id = document.id
            created += 1
        except DuplicateDocumentError as exc:
            document_id = UUID(exc.existing_id)
            existing = await container.documents.get(owner, document_id)
            if existing.status is not DocumentStatus.READY:
                # Hosts with an ephemeral disk lose stored files on restart; the corpus
                # still has them, so put the bytes back before ingesting again.
                await container.storage.save(existing.storage_key, path.read_bytes())
            if existing.status is DocumentStatus.FAILED:
                # e.g. the first start ran before the OpenAI key or credit was in place
                await container.documents.reprocess(owner, document_id)
                log.info("demo.seed_requeued", filename=path.name, error=existing.error)
        except DomainError as exc:
            log.warning("demo.seed_document_failed", filename=path.name, error=str(exc))
            continue
        if settings.ingestion_mode is IngestionMode.INLINE:
            # claim() returns None for documents that are already ready: a cheap no-op.
            await container.ingestion.process_document(document_id)
    log.info("demo.seeded", created=created, tenant=settings.demo_tenant_id)
    return created
