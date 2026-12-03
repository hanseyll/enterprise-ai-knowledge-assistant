"""Provider adapters against a mocked OpenAI HTTP API (no network, deterministic)."""

from __future__ import annotations

import json
from typing import Any

import httpx2
import openai
import pytest

from app.domain.errors import ProviderError
from app.infrastructure.cache import MemoryCache
from app.infrastructure.document_processing.tokenizer import ApproximateTokenizer
from app.infrastructure.embeddings.providers import (
    CachedQueryEmbeddingProvider,
    HashingEmbeddingProvider,
    OpenAIEmbeddingProvider,
)
from app.infrastructure.llm.chat_models import ExtractiveChatModel, OpenAIChatModel


def mock_client(handler: Any) -> tuple[openai.AsyncOpenAI, list[dict[str, Any]]]:
    seen: list[dict[str, Any]] = []

    def _handle(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        seen.append({"path": request.url.path, "body": body, "headers": dict(request.headers)})
        return handler(request, body)

    client = openai.AsyncOpenAI(
        api_key="sk-test-not-real",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(_handle)),
    )
    return client, seen


def embeddings_response(body: dict[str, Any], dims: int) -> httpx2.Response:
    inputs = body["input"]
    data = [
        {"object": "embedding", "index": i, "embedding": [float(i + 1)] * dims}
        for i in range(len(inputs))
    ]
    data.reverse()  # the API does not guarantee order; adapter must sort by index
    return httpx2.Response(
        200,
        json={
            "object": "list",
            "data": data,
            "model": body["model"],
            "usage": {"prompt_tokens": 7 * len(inputs), "total_tokens": 7 * len(inputs)},
        },
    )


class TestOpenAIEmbeddings:
    async def test_batches_orders_and_counts_tokens(self) -> None:
        client, seen = mock_client(lambda req, body: embeddings_response(body, 4))
        provider = OpenAIEmbeddingProvider(
            client, model="text-embedding-3-small", dimensions=4, batch_size=2
        )
        result = await provider.embed_documents(["a", "b", "c"])
        assert len(seen) == 2  # 3 inputs / batch of 2
        assert seen[0]["body"]["dimensions"] == 4
        assert result.vectors == [[1.0] * 4, [2.0] * 4, [1.0] * 4]
        assert result.usage.prompt_tokens == 21
        assert seen[0]["headers"]["authorization"] == "Bearer sk-test-not-real"

    async def test_dimension_mismatch_is_rejected(self) -> None:
        client, _ = mock_client(lambda req, body: embeddings_response(body, 3))
        provider = OpenAIEmbeddingProvider(
            client, model="text-embedding-3-small", dimensions=4, batch_size=8
        )
        with pytest.raises(ProviderError, match="dimension mismatch"):
            await provider.embed_query("x")

    async def test_http_errors_become_provider_errors(self) -> None:
        client, _ = mock_client(
            lambda req, body: httpx2.Response(503, json={"error": {"message": "overloaded"}})
        )
        provider = OpenAIEmbeddingProvider(
            client, model="text-embedding-3-small", dimensions=4, batch_size=8
        )
        with pytest.raises(ProviderError):
            await provider.embed_query("x")


def chat_response(content: str, finish_reason: str = "stop") -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "id": "chatcmpl-1",
            "object": "chat.completion",
            "created": 0,
            "model": "gpt-4.1-mini-2025-04-14",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": finish_reason,
                    "message": {"role": "assistant", "content": content, "refusal": None},
                }
            ],
            "usage": {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150},
        },
    )


class TestOpenAIChat:
    async def test_structured_output_request_and_parse(self) -> None:
        payload = {"answer": "Yes [S1]", "citations": ["S1"], "insufficient_evidence": False}
        client, seen = mock_client(lambda req, body: chat_response(json.dumps(payload)))
        model = OpenAIChatModel(client, model="gpt-4.1-mini", temperature=0.0)
        schema = {"type": "object", "properties": {}, "additionalProperties": False}
        result = await model.complete_json(
            system="sys",
            user="usr",
            schema_name="grounded_answer",
            schema=schema,
            max_output_tokens=50,
        )
        body = seen[0]["body"]
        assert body["response_format"]["type"] == "json_schema"
        assert body["response_format"]["json_schema"]["strict"] is True
        assert body["messages"][0] == {"role": "system", "content": "sys"}
        assert body["temperature"] == 0.0
        assert body["max_completion_tokens"] == 50
        assert result.data == payload
        assert (result.usage.prompt_tokens, result.usage.completion_tokens) == (120, 30)
        assert result.usage.model == "gpt-4.1-mini-2025-04-14"

    async def test_reasoning_models_omit_temperature(self) -> None:
        client, seen = mock_client(lambda req, body: chat_response("{}"))
        model = OpenAIChatModel(client, model="gpt-5-mini", temperature=0.0)
        await model.complete_json(
            system="s", user="u", schema_name="x", schema={}, max_output_tokens=5
        )
        assert "temperature" not in seen[0]["body"]

    async def test_truncated_output_is_an_error(self) -> None:
        client, _ = mock_client(lambda req, body: chat_response('{"answer": "cut', "length"))
        model = OpenAIChatModel(client, model="gpt-4.1-mini", temperature=0.0)
        with pytest.raises(ProviderError, match="truncated"):
            await model.complete_json(
                system="s", user="u", schema_name="x", schema={}, max_output_tokens=5
            )

    async def test_invalid_json(self) -> None:
        client, _ = mock_client(lambda req, body: chat_response("not json"))
        model = OpenAIChatModel(client, model="gpt-4.1-mini", temperature=0.0)
        with pytest.raises(ProviderError, match="invalid JSON"):
            await model.complete_json(
                system="s", user="u", schema_name="x", schema={}, max_output_tokens=5
            )


class TestHashingEmbeddings:
    async def test_deterministic_and_normalised(self) -> None:
        provider = HashingEmbeddingProvider(dimensions=64)
        a = (await provider.embed_query("Remote work policy")).vectors[0]
        b = (await provider.embed_query("Remote work policy")).vectors[0]
        assert a == b
        assert abs(sum(x * x for x in a) - 1.0) < 1e-9

    async def test_lexical_similarity_ordering(self) -> None:
        p = HashingEmbeddingProvider(dimensions=512)
        q = p.embed("how many vacation days do employees get")
        related = p.embed("Employees get 25 vacation days per year")
        unrelated = p.embed("The VPN client must be updated monthly")
        dot = lambda x, y: sum(i * j for i, j in zip(x, y, strict=True))  # noqa: E731
        assert dot(q, related) > dot(q, unrelated)


class CountingProvider(HashingEmbeddingProvider):
    calls = 0

    async def embed_query(self, text: str):  # type: ignore[no-untyped-def]
        CountingProvider.calls += 1
        return await super().embed_query(text)


class BrokenCache:
    async def get(self, key: str) -> bytes | None:
        raise ConnectionError("redis down")

    async def set(self, key: str, value: bytes, ttl_seconds: int) -> None:
        raise ConnectionError("redis down")


class TestQueryEmbeddingCache:
    async def test_hit_skips_provider_and_bills_nothing(self) -> None:
        CountingProvider.calls = 0
        cached = CachedQueryEmbeddingProvider(
            CountingProvider(dimensions=32), MemoryCache(), ttl_seconds=60
        )
        first = await cached.embed_query("vacation")
        second = await cached.embed_query("vacation")
        assert CountingProvider.calls == 1
        assert [round(x, 5) for x in first.vectors[0]] == [round(x, 5) for x in second.vectors[0]]
        assert second.usage.prompt_tokens == 0

    async def test_cache_outage_degrades_gracefully(self) -> None:
        cached = CachedQueryEmbeddingProvider(
            HashingEmbeddingProvider(dimensions=8), BrokenCache(), ttl_seconds=60
        )
        result = await cached.embed_query("still works")
        assert len(result.vectors[0]) == 8


class TestExtractiveModel:
    async def test_answers_with_citations_from_prompt(self) -> None:
        from app.application.prompts import PromptSource, build_answer_prompt

        prompt = build_answer_prompt(
            "How many vacation days do employees get?",
            [
                PromptSource("S1", "VPN", "The VPN must be used on public networks."),
                PromptSource(
                    "S2", "Leave", "Employees get 25 vacation days per year. Unused days expire."
                ),
            ],
        )
        model = ExtractiveChatModel(ApproximateTokenizer())
        result = await model.complete_json(
            system="s", user=prompt, schema_name="grounded_answer", schema={}, max_output_tokens=100
        )
        assert result.data["insufficient_evidence"] is False
        assert result.data["citations"] == ["S2"]
        assert "25 vacation days per year. [S2]" in result.data["answer"]

    async def test_insufficient_when_no_overlap(self) -> None:
        from app.application.prompts import PromptSource, build_answer_prompt

        prompt = build_answer_prompt(
            "What is the parking policy?", [PromptSource("S1", "VPN", "Use the VPN.")]
        )
        model = ExtractiveChatModel(ApproximateTokenizer())
        result = await model.complete_json(
            system="s", user=prompt, schema_name="grounded_answer", schema={}, max_output_tokens=100
        )
        assert result.data["insufficient_evidence"] is True
        assert result.data["citations"] == []
