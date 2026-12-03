"""Endpoints and behaviour added for the web UI: service info, identity, demo sign-in with
server-defined personas, sample-corpus seeding, the uploads switch and SPA serving."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.container import Container, build_container
from app.demo import PERSONAS, seed_sample_corpus, title_from_filename
from app.main import create_app
from tests.conftest import TokenFactory, make_settings
from tests.fakes import MemoryStorage, MemoryUnitOfWorkFactory

CORPUS = Path(__file__).resolve().parents[2] / "data" / "sample_corpus"


def _container(**overrides: Any) -> Container:
    settings = make_settings(demo_corpus_dir=CORPUS, **overrides)
    return build_container(settings, uow_factory=MemoryUnitOfWorkFactory(), storage=MemoryStorage())


async def _client(container: Container) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(container.settings, container=container)
    app.state.container = container
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.fixture
def demo_container() -> Container:
    return _container(demo_auth_enabled=True)


@pytest.fixture
async def demo_client(demo_container: Container) -> AsyncIterator[httpx.AsyncClient]:
    async for c in _client(demo_container):
        yield c


async def _persona_headers(client: httpx.AsyncClient, persona: str) -> dict[str, str]:
    r = await client.post("/v1/demo/token", json={"persona": persona})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


class TestServiceInfo:
    async def test_info_is_public_and_reflects_settings(self, client: httpx.AsyncClient) -> None:
        r = await client.get("/v1/info")
        assert r.status_code == 200
        body = r.json()
        assert body["uploads_enabled"] is True
        assert body["demo_auth_enabled"] is False
        assert body["offline_providers"] is True
        assert set(body["search_modes"]) == {"semantic", "keyword", "hybrid"}

    async def test_me_returns_the_token_identity(
        self, client: httpx.AsyncClient, auth: TokenFactory
    ) -> None:
        r = await client.get("/v1/me", headers=auth(roles=("viewer",), groups=("finance",)))
        assert r.json() == {
            "user_id": "alice",
            "tenant_id": "acme",
            "roles": ["viewer"],
            "groups": ["finance"],
            "can_upload": False,
        }
        assert (await client.get("/v1/me")).status_code == 401


class TestDemoSignIn:
    async def test_disabled_by_default(self, client: httpx.AsyncClient) -> None:
        assert (await client.get("/v1/demo/personas")).status_code == 404
        r = await client.post("/v1/demo/token", json={"persona": "alice"})
        assert r.status_code == 404

    async def test_personas_and_token_claims_come_from_the_server(
        self, demo_client: httpx.AsyncClient
    ) -> None:
        listed = (await demo_client.get("/v1/demo/personas")).json()
        assert [p["id"] for p in listed] == [p.id for p in PERSONAS]
        me = (
            await demo_client.get("/v1/me", headers=await _persona_headers(demo_client, "carol"))
        ).json()
        # Each sign-in is its own identity carrying the persona's fixed claims.
        assert me["user_id"].startswith("carol-") and me["groups"] == ["sales"]
        assert me["roles"] == ["viewer"] and me["can_upload"] is False

    async def test_cannot_request_arbitrary_claims(self, demo_client: httpx.AsyncClient) -> None:
        r = await demo_client.post("/v1/demo/token", json={"persona": "root"})
        assert r.status_code == 404
        # Extra fields are rejected, so a caller cannot smuggle roles or groups in.
        r = await demo_client.post(
            "/v1/demo/token", json={"persona": "bob", "roles": ["admin"], "groups": ["sales"]}
        )
        assert r.status_code == 422


class TestSeedAndPersonaAcl:
    async def test_seed_is_idempotent_and_restricts_pricing(
        self, demo_container: Container, demo_client: httpx.AsyncClient
    ) -> None:
        corpus_size = sum(1 for p in CORPUS.iterdir() if p.is_file())
        assert await seed_sample_corpus(demo_container) == corpus_size
        assert await seed_sample_corpus(demo_container) == 0  # second run: nothing new

        async def titles(persona: str) -> set[str]:
            headers = await _persona_headers(demo_client, persona)
            r = await demo_client.get("/v1/documents?limit=100", headers=headers)
            items = r.json()["items"]
            assert all(d["status"] == "ready" for d in items)
            return {d["filename"] for d in items}

        assert "product_pricing_2026.md" in await titles("carol")
        bob_sees = await titles("bob")
        assert "product_pricing_2026.md" not in bob_sees
        assert len(bob_sees) == corpus_size - 1

    async def test_same_question_different_answer_per_persona(
        self, demo_container: Container, demo_client: httpx.AsyncClient
    ) -> None:
        await seed_sample_corpus(demo_container)
        question = {"question": "How much does the Business plan cost per user per month?"}
        sales = await demo_client.post(
            "/v1/query", json=question, headers=await _persona_headers(demo_client, "carol")
        )
        finance = await demo_client.post(
            "/v1/query", json=question, headers=await _persona_headers(demo_client, "bob")
        )
        sales_docs = {c["document_title"] for c in sales.json()["citations"]}
        finance_docs = {c["document_title"] for c in finance.json()["citations"]}
        assert "Product Pricing 2026" in sales_docs
        assert "Product Pricing 2026" not in finance_docs


class TestUploadsSwitch:
    async def test_uploads_can_be_disabled(self, auth: TokenFactory) -> None:
        async for c in _client(_container(uploads_enabled=False)):
            r = await c.post(
                "/v1/documents",
                headers=auth(),
                files={"file": ("a.md", b"# A\nSome text.", "text/markdown")},
            )
            assert r.status_code == 403
            assert r.json()["error"]["code"] == "permission_denied"
            assert (await c.get("/v1/info")).json()["uploads_enabled"] is False


class TestSpaServing:
    @pytest.fixture
    def dist(self, tmp_path: Path) -> Path:
        root = tmp_path / "dist"
        (root / "assets").mkdir(parents=True)
        (root / "index.html").write_text("<!doctype html><title>ui</title>", encoding="utf-8")
        (root / "assets" / "app-1a2b.js").write_text("console.log(1)", encoding="utf-8")
        (root / "favicon.svg").write_text("<svg/>", encoding="utf-8")
        (tmp_path / "secret.txt").write_text("outside the build", encoding="utf-8")
        return root

    async def test_serves_ui_without_shadowing_the_api(self, dist: Path) -> None:
        async for c in _client(_container(frontend_dist=dist)):
            root = await c.get("/")
            assert root.status_code == 200 and "<title>ui</title>" in root.text
            assert root.headers["cache-control"] == "no-cache"
            # client-side routes fall back to index.html
            assert "<title>ui</title>" in (await c.get("/documents")).text
            assert (await c.get("/assets/app-1a2b.js")).text == "console.log(1)"
            assert (await c.get("/favicon.svg")).text == "<svg/>"
            # API paths keep their own behaviour
            unknown = await c.get("/v1/does-not-exist")
            assert unknown.status_code == 404 and "<title>" not in unknown.text
            assert (await c.get("/openapi.json")).json()["info"]["title"]
            assert (await c.get("/health/live")).json() == {"status": "ok"}
            assert "swagger" in (await c.get("/docs")).text.lower()

    async def test_no_path_traversal_out_of_the_build(self, dist: Path) -> None:
        async for c in _client(_container(frontend_dist=dist)):
            for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt"):
                r = await c.get(path)
                assert "outside the build" not in r.text, path

    async def test_without_a_build_there_is_no_ui(self, tmp_path: Path) -> None:
        async for c in _client(_container(frontend_dist=tmp_path / "missing")):
            assert (await c.get("/")).status_code == 404


def test_seed_titles_keep_acronyms() -> None:
    assert title_from_filename("it_support_faq") == "IT Support FAQ"
    assert title_from_filename("product_pricing_2026") == "Product Pricing 2026"
