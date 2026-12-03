"""HTTP-level tests: contracts, status codes, auth, ACL, rate limiting, tracing."""

from __future__ import annotations

import httpx
import pytest

from app.container import build_container
from app.main import create_app
from tests.conftest import TokenFactory, make_settings
from tests.fakes import MemoryStorage, MemoryUnitOfWorkFactory

POLICY = (
    b"# Remote Work Policy\nEmployees may work remotely up to three days per week. "
    b"Remote work requires a company-managed laptop with disk encryption enabled."
)
PAYROLL = b"# Payroll Calendar\nSalaries are paid on the 25th day of every month."


async def upload(
    client: httpx.AsyncClient, headers: dict[str, str], content: bytes, name: str, **form: str
) -> httpx.Response:
    return await client.post(
        "/v1/documents",
        headers=headers,
        files={"file": (name, content, "application/octet-stream")},
        data=form,
    )


class TestHealth:
    async def test_live_and_metrics(self, client: httpx.AsyncClient) -> None:
        assert (await client.get("/health/live")).json() == {"status": "ok"}
        ready = await client.get("/health/ready")
        assert ready.status_code == 200
        metrics = await client.get("/metrics")
        assert "http_requests_total" in metrics.text

    async def test_openapi_documents_endpoints(self, client: httpx.AsyncClient) -> None:
        paths = (await client.get("/openapi.json")).json()["paths"]
        assert {"/v1/documents", "/v1/query", "/v1/search", "/v1/usage"} <= paths.keys()


class TestAuth:
    async def test_missing_and_invalid_tokens(self, client: httpx.AsyncClient) -> None:
        r = await client.get("/v1/documents")
        assert r.status_code == 401 and r.headers["www-authenticate"] == "Bearer"
        assert r.json()["error"]["code"] == "unauthenticated"
        r = await client.get("/v1/documents", headers={"Authorization": "Bearer not.a.jwt"})
        assert r.status_code == 401

    async def test_viewer_cannot_upload(
        self, client: httpx.AsyncClient, auth: TokenFactory
    ) -> None:
        r = await upload(client, auth(roles=("viewer",)), POLICY, "p.md")
        assert r.status_code == 403

    async def test_request_id_propagation(self, client: httpx.AsyncClient) -> None:
        r = await client.get("/health/live", headers={"X-Request-ID": "trace-abc-12345"})
        assert r.headers["x-request-id"] == "trace-abc-12345"
        r = await client.get("/health/live", headers={"X-Request-ID": "bad id\n"})
        assert r.headers["x-request-id"] != "bad id\n" and len(r.headers["x-request-id"]) == 32


class TestDocumentsApi:
    async def test_upload_ingest_list_get_chunks_delete(
        self, client: httpx.AsyncClient, auth: TokenFactory
    ) -> None:
        h = auth()
        r = await upload(client, h, POLICY, "remote.md", tags="hr,policy", title="Remote Work")
        assert r.status_code == 202, r.text
        doc = r.json()
        assert doc["status"] == "pending" and doc["tags"] == ["hr", "policy"]
        # inline ingestion runs as a background task before the ASGI call completes
        r = await client.get(f"/v1/documents/{doc['id']}", headers=h)
        assert r.json()["status"] == "ready" and r.json()["chunk_count"] >= 1
        listed = (await client.get("/v1/documents?status=ready", headers=h)).json()
        assert [d["id"] for d in listed["items"]] == [doc["id"]]
        chunks = (await client.get(f"/v1/documents/{doc['id']}/chunks", headers=h)).json()
        assert chunks[0]["heading"] == "Remote Work Policy"
        assert (await client.delete(f"/v1/documents/{doc['id']}", headers=h)).status_code == 204
        assert (await client.get(f"/v1/documents/{doc['id']}", headers=h)).status_code == 404

    async def test_duplicate_upload_conflict(
        self, client: httpx.AsyncClient, auth: TokenFactory
    ) -> None:
        first = await upload(client, auth(), POLICY, "a.md")
        dup = await upload(client, auth(), POLICY, "b.md")
        assert dup.status_code == 409
        assert dup.json()["error"]["existing_document_id"] == first.json()["id"]

    @pytest.mark.parametrize(
        ("name", "content", "status"),
        [("x.exe", b"MZ", 415), ("x.pdf", b"not a pdf", 415), ("x.txt", b"", 422)],
    )
    async def test_upload_validation(
        self, client: httpx.AsyncClient, auth: TokenFactory, name: str, content: bytes, status: int
    ) -> None:
        r = await upload(client, auth(), content, name)
        assert r.status_code == status, r.text

    async def test_upload_too_large(self, auth: TokenFactory) -> None:
        settings = make_settings(max_upload_mb=1)
        container = build_container(
            settings, uow_factory=MemoryUnitOfWorkFactory(), storage=MemoryStorage()
        )
        app = create_app(settings, container=container)
        app.state.container = container
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://t"
        ) as c:
            r = await upload(c, auth(), b"a" * (1024 * 1024 + 1), "big.txt")
        assert r.status_code == 413

    async def test_cross_tenant_isolation(
        self, client: httpx.AsyncClient, auth: TokenFactory
    ) -> None:
        doc = (await upload(client, auth(), POLICY, "p.md")).json()
        intruder = auth(user="mallory", tenant="evilcorp", roles=("admin",))
        assert (await client.get(f"/v1/documents/{doc['id']}", headers=intruder)).status_code == 404
        assert (
            await client.delete(f"/v1/documents/{doc['id']}", headers=intruder)
        ).status_code == 404
        assert (await client.get("/v1/documents", headers=intruder)).json()["items"] == []

    async def test_reprocess(self, client: httpx.AsyncClient, auth: TokenFactory) -> None:
        doc = (await upload(client, auth(), POLICY, "p.md")).json()
        r = await client.post(f"/v1/documents/{doc['id']}/reprocess", headers=auth())
        assert r.status_code == 202
        assert (await client.get(f"/v1/documents/{doc['id']}", headers=auth())).json()[
            "status"
        ] == "ready"
        viewer = auth(user="carol", roles=("viewer",))
        assert (
            await client.post(f"/v1/documents/{doc['id']}/reprocess", headers=viewer)
        ).status_code == 403


class TestQueryApi:
    async def test_query_returns_grounded_answer(
        self, client: httpx.AsyncClient, auth: TokenFactory
    ) -> None:
        await upload(client, auth(), POLICY, "remote.md")
        await upload(client, auth(), PAYROLL, "payroll.md")
        r = await client.post(
            "/v1/query",
            headers=auth(user="carol", roles=("viewer",)),
            json={
                "question": "How many days per week can employees work remotely?",
                "include_retrieved": True,
            },
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["insufficient_evidence"] is False
        assert body["citations"][0]["document_title"] == "remote"
        assert "three days per week" in body["answer"]
        assert body["prompt_version"] == "rag-v1"
        assert body["usage"]["total_tokens"] > 0 and body["retrieved"]
        assert body["request_id"] == r.headers["x-request-id"]

    async def test_restricted_documents_never_reach_unauthorized_users(
        self, client: httpx.AsyncClient, auth: TokenFactory
    ) -> None:
        await upload(
            client, auth(), PAYROLL, "payroll.md", visibility="restricted", allowed_groups="finance"
        )
        q = {"question": "When are salaries paid?", "include_retrieved": True}
        outsider = (
            await client.post("/v1/query", headers=auth(user="carol", roles=("viewer",)), json=q)
        ).json()
        assert outsider["insufficient_evidence"] is True and outsider["retrieved"] == []
        insider = (
            await client.post(
                "/v1/query",
                headers=auth(user="bob", roles=("viewer",), groups=("finance",)),
                json=q,
            )
        ).json()
        assert insider["insufficient_evidence"] is False and "25th" in insider["answer"]

    async def test_search_endpoint_and_filters(
        self, client: httpx.AsyncClient, auth: TokenFactory
    ) -> None:
        remote = (await upload(client, auth(), POLICY, "remote.md")).json()
        await upload(client, auth(), PAYROLL, "payroll.md")
        r = await client.post(
            "/v1/search",
            headers=auth(),
            json={
                "query": "laptop encryption",
                "mode": "keyword",
                "filters": {"document_ids": [remote["id"]]},
            },
        )
        hits = r.json()["results"]
        assert hits and {h["document_id"] for h in hits} == {remote["id"]}
        assert hits[0]["keyword_rank"] is not None

    async def test_request_validation(self, client: httpx.AsyncClient, auth: TokenFactory) -> None:
        r = await client.post("/v1/query", headers=auth(), json={"question": "x" * 2001})
        assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_request"
        r = await client.post("/v1/query", headers=auth(), json={"question": "ok", "top_k": 500})
        assert r.status_code == 422
        r = await client.post("/v1/query", headers=auth(), json={"question": "ok", "unknown": 1})
        assert r.status_code == 422

    async def test_usage_report(self, client: httpx.AsyncClient, auth: TokenFactory) -> None:
        await upload(client, auth(), POLICY, "remote.md")
        await client.post("/v1/query", headers=auth(), json={"question": "remote work days?"})
        me = (await client.get("/v1/usage", headers=auth())).json()
        assert me["total_queries"] == 1
        assert (await client.get("/v1/usage?scope=tenant", headers=auth())).status_code == 403
        tenant = (
            await client.get("/v1/usage?scope=tenant", headers=auth(user="root", roles=("admin",)))
        ).json()
        assert tenant["total_queries"] == 1


async def test_rate_limit(auth: TokenFactory) -> None:
    settings = make_settings(rate_limit_per_minute=2)
    container = build_container(
        settings, uow_factory=MemoryUnitOfWorkFactory(), storage=MemoryStorage()
    )
    app = create_app(settings, container=container)
    app.state.container = container
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        statuses = [
            (await c.post("/v1/search", headers=auth(), json={"query": "x"})).status_code
            for _ in range(3)
        ]
        r = await c.post("/v1/search", headers=auth(), json={"query": "x"})
        other_user = await c.post("/v1/search", headers=auth(user="zoe"), json={"query": "x"})
    assert statuses == [200, 200, 429]
    assert int(r.headers["retry-after"]) >= 1
    assert other_user.status_code == 200  # limits are per user
