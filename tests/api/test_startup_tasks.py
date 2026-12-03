"""Background work started with the API: sample-corpus seeding, inline-mode retries and
upload retention. These run inside the lifespan, so they are tested through it."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path

from app.container import Container, build_container
from app.demo import SEED_OWNER_ID, seed_sample_corpus
from app.domain.entities import DocumentStatus, Principal, Role, Visibility
from app.infrastructure.embeddings.providers import HashingEmbeddingProvider
from app.main import create_app
from app.workers.ingestion_worker import poll_queue
from tests.conftest import TEST_DIMENSIONS, make_settings
from tests.fakes import FlakyEmbeddingProvider, MemoryStorage, MemoryUnitOfWorkFactory

CORPUS = Path(__file__).resolve().parents[2] / "data" / "sample_corpus"
CORPUS_SIZE = sum(1 for p in CORPUS.iterdir() if p.is_file())
SEED_OWNER = Principal(SEED_OWNER_ID, "acme", frozenset({Role.EDITOR}))


async def _statuses(container: Container) -> list[DocumentStatus]:
    docs = await container.documents.list_visible(SEED_OWNER, status=None, limit=100, offset=0)
    return [d.status for d in docs]


async def _wait_until(predicate: Callable[[], Awaitable[bool]]) -> None:
    async with asyncio.timeout(5):
        while not await predicate():  # noqa: ASYNC110 - polls state owned by another task
            await asyncio.sleep(0.02)


async def test_lifespan_seeds_in_the_background_and_shuts_down_cleanly() -> None:
    settings = make_settings(
        database_backend="memory",
        demo_seed_corpus=True,
        demo_corpus_dir=CORPUS,
        upload_retention_hours=24,
        frontend_dist=None,
    )
    app = create_app(settings)  # no container passed: the app owns its background tasks
    async with app.router.lifespan_context(app):
        container: Container = app.state.container

        async def all_ready() -> bool:
            statuses = await _statuses(container)
            return len(statuses) == CORPUS_SIZE and set(statuses) == {DocumentStatus.READY}

        await _wait_until(all_ready)


async def test_inline_mode_retries_are_picked_up_by_the_queue_poller() -> None:
    settings = make_settings(worker_poll_interval_seconds=0.01)
    flaky = FlakyEmbeddingProvider(HashingEmbeddingProvider(dimensions=TEST_DIMENSIONS), 1)
    uow = MemoryUnitOfWorkFactory()
    container = build_container(settings, uow_factory=uow, storage=MemoryStorage(), embedder=flaky)
    doc = await container.documents.upload(
        SEED_OWNER,
        filename="note.md",
        data=b"# Note\nA transient provider error hits this upload once.",
        title=None,
        visibility=Visibility.TENANT,
        allowed_groups=(),
        tags=(),
    )
    first = await container.ingestion.process_document(doc.id)  # what the upload route does
    assert first is not None and first.status is DocumentStatus.PENDING
    uow.store.available_at[doc.id] = uow.store.available_at[doc.id].replace(year=2000)

    stop = asyncio.Event()
    poller = asyncio.create_task(poll_queue(container, stop))
    try:

        async def ready() -> bool:
            return (await container.documents.get(SEED_OWNER, doc.id)).status is (
                DocumentStatus.READY
            )

        await _wait_until(ready)
    finally:
        stop.set()
        await poller


async def test_seed_requeues_sample_documents_that_failed() -> None:
    settings = make_settings(demo_corpus_dir=CORPUS)
    flaky = FlakyEmbeddingProvider(HashingEmbeddingProvider(dimensions=TEST_DIMENSIONS), 0)
    uow = MemoryUnitOfWorkFactory()
    container = build_container(settings, uow_factory=uow, storage=MemoryStorage(), embedder=flaky)
    flaky.failures = 10_000  # first start: the provider is down (no key, no credit, ...)
    await seed_sample_corpus(container)
    for document in uow.store.documents.values():  # ...until the retries ran out
        document.status = DocumentStatus.FAILED
    storage = container.storage
    assert isinstance(storage, MemoryStorage)
    storage.blobs.clear()  # and the restart wiped the (ephemeral) disk
    flaky.failures = 0  # fixed and restarted
    assert await seed_sample_corpus(container) == 0  # nothing new uploaded
    assert set(await _statuses(container)) == {DocumentStatus.READY}


async def test_missing_stored_file_fails_once_with_a_clear_error() -> None:
    storage = MemoryStorage()
    container = build_container(
        make_settings(), uow_factory=MemoryUnitOfWorkFactory(), storage=storage
    )
    doc = await container.documents.upload(
        SEED_OWNER,
        filename="gone.md",
        data=b"# Gone\nThe disk was reset before ingestion.",
        title=None,
        visibility=Visibility.TENANT,
        allowed_groups=(),
        tags=(),
    )
    storage.blobs.clear()
    outcome = await container.ingestion.process_document(doc.id)
    assert outcome is not None and outcome.status is DocumentStatus.FAILED
    stored = await container.documents.get(SEED_OWNER, doc.id)
    assert stored.attempts == 1 and "stored file is missing" in (stored.error or "")
