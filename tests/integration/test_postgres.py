"""Repository, vector search, ACL and job-queue behaviour against real PostgreSQL + pgvector."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
import pytest
from sqlalchemy import text

from app.container import Container
from app.core.config import SearchMode
from app.domain.entities import DocumentStatus, Role, SearchFilters, Visibility
from app.main import create_app
from tests.conftest import principal

pytestmark = pytest.mark.integration

ALICE = principal("alice", roles=(Role.EDITOR,))
BOB = principal("bob", roles=(Role.VIEWER,), groups=("finance",))
CAROL = principal("carol", roles=(Role.VIEWER,))
ADMIN = principal("root", roles=(Role.ADMIN,))
MALLORY = principal("mallory", tenant="evilcorp", roles=(Role.ADMIN,))

DOCS = {
    "vacation.md": (
        "# Vacation\nEmployees receive 25 vacation days per year.",
        Visibility.TENANT,
        (),
        ("hr",),
    ),
    "salaries.md": (
        "# Salaries\nSenior engineers earn 120k to 150k EUR.",
        Visibility.RESTRICTED,
        ("finance",),
        ("finance",),
    ),
    "notes.md": (
        "# Private notes\nAlice's draft about the vacation reorganisation.",
        Visibility.PRIVATE,
        (),
        (),
    ),
}


async def seed(c: Container) -> dict[str, str]:
    ids = {}
    for name, (body, vis, groups, tags) in DOCS.items():
        doc = await c.documents.upload(
            ALICE,
            filename=name,
            data=body.encode(),
            title=None,
            visibility=vis,
            allowed_groups=groups,
            tags=tags,
        )
        outcome = await c.ingestion.process_document(doc.id)
        assert outcome and outcome.status is DocumentStatus.READY
        ids[name] = str(doc.id)
    return ids


async def test_schema_has_pgvector_and_indexes(pg_container: Container) -> None:
    assert pg_container.engine is not None
    async with pg_container.engine.connect() as conn:
        ext = await conn.scalar(text("SELECT extversion FROM pg_extension WHERE extname='vector'"))
        idx = await conn.scalar(
            text("SELECT indexdef FROM pg_indexes WHERE indexname='ix_chunks_embedding_hnsw'")
        )
    assert ext is not None
    assert "hnsw" in idx and "vector_cosine_ops" in idx
    async with pg_container.uow_factory() as uow:
        assert await uow.chunks.embedding_dimensions() == 1536


async def test_semantic_search_orders_by_cosine_similarity(pg_container: Container) -> None:
    await seed(pg_container)
    res = await pg_container.retrieval.retrieve(
        ADMIN,
        "how many vacation days per year",
        top_k=3,
        mode=SearchMode.SEMANTIC,
        filters=SearchFilters(),
        similarity_threshold=-1.0,
    )
    sims = [c.similarity for c in res.chunks]
    assert sims == sorted(sims, reverse=True)
    assert "25 vacation days" in res.chunks[0].content


async def test_sql_acl_matches_domain_acl(pg_container: Container) -> None:
    ids = await seed(pg_container)
    for who in (ALICE, BOB, CAROL, ADMIN, MALLORY):
        res = await pg_container.retrieval.retrieve(
            who,
            "vacation salaries engineers notes",
            top_k=10,
            mode=SearchMode.HYBRID,
            filters=SearchFilters(),
            similarity_threshold=-1.0,
        )
        seen = {str(c.document_id) for c in res.chunks}
        listed = {str(d.id) for d in await pg_container.documents.list_visible(who)}
        expected = set()
        for doc_id in ids.values():
            doc = await pg_container.documents.get(ADMIN, UUID(doc_id))
            if doc.is_visible_to(who):
                expected.add(doc_id)
        assert seen <= expected, who
        assert listed == expected, who
    assert ids["salaries.md"] not in {
        str(c.document_id)
        for c in (
            await pg_container.retrieval.retrieve(
                CAROL,
                "senior engineers earn",
                top_k=10,
                mode=SearchMode.HYBRID,
                filters=SearchFilters(),
                similarity_threshold=-1.0,
            )
        ).chunks
    }


async def test_keyword_search_is_injection_safe(pg_container: Container) -> None:
    await seed(pg_container)
    for nasty in ["vacation' OR 1=1 --", "a & | ! : * ( )", "'); DROP TABLE chunks; --", "!!!"]:
        res = await pg_container.retrieval.retrieve(
            ADMIN,
            nasty,
            top_k=5,
            mode=SearchMode.KEYWORD,
            filters=SearchFilters(),
            similarity_threshold=0.0,
        )
        assert isinstance(res.chunks, list)
    async with pg_container.uow_factory() as uow:
        assert (
            len(
                await uow.chunks.list_for_document(
                    (await pg_container.documents.list_visible(ADMIN))[0].id, limit=5, offset=0
                )
            )
            >= 1
        )


async def test_metadata_filters(pg_container: Container) -> None:
    ids = await seed(pg_container)
    res = await pg_container.retrieval.retrieve(
        ADMIN,
        "vacation",
        top_k=10,
        mode=SearchMode.HYBRID,
        filters=SearchFilters(tags=("hr",)),
        similarity_threshold=-1.0,
    )
    assert {str(c.document_id) for c in res.chunks} == {ids["vacation.md"]}


async def test_skip_locked_claims_are_exclusive(pg_container: Container) -> None:
    for i in range(4):
        await pg_container.documents.upload(
            ALICE,
            filename=f"d{i}.txt",
            data=f"document number {i}".encode(),
            title=None,
            visibility=Visibility.TENANT,
            allowed_groups=(),
            tags=(),
        )

    async def claim() -> str | None:
        async with pg_container.uow_factory() as uow:
            doc = await uow.documents.claim_next(max_attempts=3, lease_seconds=60)
            await asyncio.sleep(0.05)  # hold the row lock while others try
            await uow.commit()
            return str(doc.id) if doc else None

    claimed = await asyncio.gather(*(claim() for _ in range(6)))
    got = [c for c in claimed if c]
    assert len(got) == 4 and len(set(got)) == 4


async def test_expired_lease_is_recovered(pg_container: Container) -> None:
    doc = await pg_container.documents.upload(
        ALICE,
        filename="x.txt",
        data=b"lease test",
        title=None,
        visibility=Visibility.TENANT,
        allowed_groups=(),
        tags=(),
    )
    async with pg_container.uow_factory() as uow:
        claimed = await uow.documents.claim_next(max_attempts=3, lease_seconds=60)
        await uow.commit()
    assert claimed and claimed.id == doc.id
    async with pg_container.uow_factory() as uow:  # nothing runnable while the lease is valid
        assert await uow.documents.claim_next(max_attempts=3, lease_seconds=60) is None
        await uow._session.execute(
            text("UPDATE documents SET locked_until = now() - interval '1 minute'")
        )
        await uow.commit()
    outcome = await pg_container.ingestion.process_next()  # a "new worker" recovers the job
    assert outcome and outcome.status is DocumentStatus.READY
    assert (await pg_container.documents.get(ALICE, doc.id)).attempts == 2


async def test_end_to_end_api_and_usage(pg_container: Container) -> None:
    app = create_app(pg_container.settings, container=pg_container)
    app.state.container = pg_container
    from app.core.security import create_access_token

    token = create_access_token(
        pg_container.settings, user_id="alice", tenant_id="acme", roles=["editor"]
    )
    h = {"Authorization": f"Bearer {token}"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        r = await c.post(
            "/v1/documents", headers=h, files={"file": ("v.md", DOCS["vacation.md"][0].encode())}
        )
        assert r.status_code == 202
        q = await c.post(
            "/v1/query", headers=h, json={"question": "How many vacation days per year?"}
        )
        assert q.status_code == 200 and q.json()["citations"], q.text
        ready = await c.get("/health/ready")
        assert ready.json()["checks"]["database"] == "ok"
        usage = (await c.get("/v1/usage", headers=h)).json()
    assert usage["total_queries"] == 1
    async with pg_container.uow_factory() as uow:
        rows = await uow.query_logs.usage_summary(
            tenant_id="acme",
            user_id=None,
            since=datetime.now(UTC) - timedelta(days=1),
            until=datetime.now(UTC) + timedelta(days=1),
        )
    assert rows[0].queries == 1


async def test_retention_purge_spans_tenants_and_keeps_excluded_owners(
    pg_container: Container,
) -> None:
    ids = await seed(pg_container)  # owned by alice
    theirs = await pg_container.documents.upload(
        MALLORY,
        filename="other-tenant.txt",
        data=b"another tenant's upload",
        title=None,
        visibility=Visibility.PRIVATE,
        allowed_groups=(),
        tags=(),
    )
    async with pg_container.uow_factory() as uow:
        await uow._session.execute(
            text("UPDATE documents SET created_at = now() - interval '2 days'")
        )
        await uow.commit()
    cutoff = datetime.now(UTC) - timedelta(days=1)
    # alice's documents stand in for the seed corpus here
    purged = await pg_container.documents.purge_created_before(
        cutoff, keep_owner_ids=("alice",), batch_size=1
    )
    assert purged == 1
    async with pg_container.uow_factory() as uow:
        left = await uow.documents.list_created_before(
            datetime.now(UTC), exclude_owner_ids=(), limit=100
        )
        assert {str(d.id) for d in left} == set(ids.values())
        assert await uow.documents.get(theirs.id, "evilcorp") is None
        chunks = await uow._session.scalar(
            text("SELECT count(*) FROM chunks WHERE document_id = :id"), {"id": theirs.id}
        )
        assert chunks == 0
