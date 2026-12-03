"""Protections for a public deployment that accepts uploads (docs/DEPLOYMENT.md): per-visitor
identities, forced-private uploads, retention, daily quotas, demo sign-in throttling and
hosted-Postgres URL handling."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.container import Container, build_container
from app.core.config import Settings
from app.demo import SEED_OWNER_ID, seed_sample_corpus
from app.domain.entities import utcnow
from app.main import create_app
from app.retention import purge_expired_uploads
from tests.conftest import TokenFactory, make_settings
from tests.fakes import MemoryStorage, MemoryUnitOfWorkFactory

CORPUS = Path(__file__).resolve().parents[2] / "data" / "sample_corpus"
NOTE = b"# Team offsite\nThe offsite is in Lisbon on 12 March."


def _container(**overrides: Any) -> Container:
    settings = make_settings(demo_corpus_dir=CORPUS, demo_auth_enabled=True, **overrides)
    return build_container(settings, uow_factory=MemoryUnitOfWorkFactory(), storage=MemoryStorage())


async def _client(container: Container) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(container.settings, container=container)
    app.state.container = container
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def _sign_in(c: httpx.AsyncClient, persona: str) -> dict[str, str]:
    r = await c.post("/v1/demo/token", json={"persona": persona})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def _upload(
    c: httpx.AsyncClient, headers: dict[str, str], body: bytes = NOTE, **form: str
) -> httpx.Response:
    return await c.post(
        "/v1/documents",
        headers=headers,
        files={"file": ("offsite.md", body, "text/markdown")},
        data=form,
    )


async def _filenames(c: httpx.AsyncClient, headers: dict[str, str]) -> set[str]:
    r = await c.get("/v1/documents?limit=200", headers=headers)
    return {d["filename"] for d in r.json()["items"]}


class TestVisitorIsolation:
    async def test_uploads_are_private_to_the_visitor_who_made_them(self) -> None:
        container = _container(uploads_force_private=True)
        await seed_sample_corpus(container)
        async for c in _client(container):
            first, second = await _sign_in(c, "alice"), await _sign_in(c, "alice")
            # The form asks for tenant-wide visibility; the deployment overrides it.
            r = await _upload(c, first, visibility="tenant")
            assert r.status_code == 202, r.text
            assert r.json()["visibility"] == "private"

            assert "offsite.md" in await _filenames(c, first)
            other = await _filenames(c, second)  # same persona, different visitor
            assert "offsite.md" not in other
            assert "employee_handbook.md" in other  # the shared sample corpus stays visible

            answer = await c.post(
                "/v1/query", headers=second, json={"question": "Where is the team offsite?"}
            )
            assert "Lisbon" not in answer.text

    async def test_info_describes_the_upload_policy(self) -> None:
        container = _container(
            uploads_force_private=True, upload_retention_hours=24, uploads_per_user_per_day=5
        )
        async for c in _client(container):
            info = (await c.get("/v1/info")).json()
        assert info["uploads_private"] is True
        assert info["upload_retention_hours"] == 24
        assert info["uploads_per_day"] == 5

    async def test_info_reports_no_limits_by_default(self, client: httpx.AsyncClient) -> None:
        info = (await client.get("/v1/info")).json()
        assert info["uploads_private"] is False
        assert info["upload_retention_hours"] is None and info["uploads_per_day"] is None


class TestQuotas:
    async def test_per_user_daily_upload_limit(self) -> None:
        async for c in _client(_container(uploads_per_user_per_day=1)):
            alice = await _sign_in(c, "alice")
            assert (await _upload(c, alice)).status_code == 202
            r = await _upload(c, alice, body=b"# Other\nA different file.")
            assert r.status_code == 429
            assert r.json()["error"]["message"] == "upload limit reached (1 per day)"
            assert int(r.headers["Retry-After"]) > 0

    async def test_global_daily_upload_cap(self) -> None:
        async for c in _client(_container(daily_upload_cap=1)):
            assert (await _upload(c, await _sign_in(c, "alice"))).status_code == 202
            r = await _upload(c, await _sign_in(c, "alice"), body=b"# B\nAnother file.")
            assert r.status_code == 429
            assert "daily upload budget" in r.json()["error"]["message"]

    async def test_rejected_uploads_do_not_use_the_quota(self, auth: TokenFactory) -> None:
        async for c in _client(_container(uploads_per_user_per_day=1, max_upload_mb=1)):
            viewer = await _upload(c, auth(roles=("viewer",)))
            assert viewer.status_code == 403
            too_big = await _upload(c, auth(), body=b"x" * (1024 * 1024 + 1))
            assert too_big.status_code == 413
            assert (await _upload(c, auth())).status_code == 202

    async def test_global_daily_question_cap(self) -> None:
        async for c in _client(_container(daily_query_cap=2)):
            question = {"question": "What is the vacation policy?"}
            assert (await c.post("/v1/query", json=question)).status_code == 401  # not counted
            bob = await _sign_in(c, "bob")
            assert (await c.post("/v1/query", json=question, headers=bob)).status_code == 200
            search = await c.post("/v1/search", json={"query": "vacation"}, headers=bob)
            assert search.status_code == 200
            r = await c.post("/v1/query", json=question, headers=await _sign_in(c, "carol"))
            assert r.status_code == 429
            assert "daily question budget" in r.json()["error"]["message"]

    async def test_demo_sign_in_is_throttled_per_address(self) -> None:
        async for c in _client(_container(demo_tokens_per_ip_per_hour=2)):
            for _ in range(2):
                await _sign_in(c, "bob")
            r = await c.post("/v1/demo/token", json={"persona": "bob"})
            assert r.status_code == 429


class TestRetention:
    async def test_purges_old_uploads_but_keeps_seed_and_recent_ones(
        self, auth: TokenFactory
    ) -> None:
        container = _container(upload_retention_hours=24)
        seeded = await seed_sample_corpus(container)
        async for c in _client(container):
            old = (await _upload(c, auth())).json()
            recent = (await _upload(c, auth(), body=b"# Recent\nUploaded a minute ago.")).json()
        storage = container.documents._storage
        assert isinstance(storage, MemoryStorage)
        blobs_before = len(storage.blobs)

        async with container.uow_factory() as uow:  # age the first upload and the seed docs
            for document in await uow.documents.list_created_before(
                utcnow() + timedelta(seconds=1), exclude_owner_ids=(), limit=100
            ):
                if str(document.id) != old["id"] and document.owner_id != SEED_OWNER_ID:
                    continue
                document.created_at = utcnow() - timedelta(hours=25)
                await uow.documents.save(document)
            await uow.commit()

        assert await purge_expired_uploads(container) == 1
        async with container.uow_factory() as uow:
            remaining = await uow.documents.list_created_before(
                utcnow() + timedelta(seconds=1), exclude_owner_ids=(), limit=100
            )
        ids = {str(d.id) for d in remaining}
        assert old["id"] not in ids and recent["id"] in ids
        assert len(remaining) == seeded + 1  # every seed document survives
        assert len(storage.blobs) == blobs_before - 1  # the stored file went too
        assert await purge_expired_uploads(container) == 0

    async def test_disabled_by_default(self) -> None:
        assert await purge_expired_uploads(_container()) == 0


class TestDatabaseUrl:
    @pytest.mark.parametrize(
        ("given", "expected"),
        [
            (
                "postgresql://u:p@ep-x.eu-central-1.aws.neon.tech/db"
                "?sslmode=require&channel_binding=require",
                "postgresql+asyncpg://u:p@ep-x.eu-central-1.aws.neon.tech/db?ssl=require",
            ),
            ("postgres://u:p@host:5432/db", "postgresql+asyncpg://u:p@host:5432/db"),
            (
                "postgresql+asyncpg://u:p@localhost:5433/rag",
                "postgresql+asyncpg://u:p@localhost:5433/rag",
            ),
            ("postgresql://u:p@h/db?channel_binding=require", "postgresql+asyncpg://u:p@h/db"),
            ("sqlite+aiosqlite:///x.db", "sqlite+aiosqlite:///x.db"),
        ],
    )
    def test_hosted_postgres_urls_get_the_asyncpg_driver(self, given: str, expected: str) -> None:
        assert Settings(_env_file=None, database_url=given).database_url == expected  # type: ignore[call-arg]
