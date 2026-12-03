"""Deterministic test doubles. In-memory persistence lives in app.infrastructure.memory."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from app.domain.entities import TokenUsage
from app.domain.errors import ProviderError
from app.domain.ports import ChatResult, EmbeddingResult
from app.infrastructure.memory import (  # noqa: F401  (re-exported for tests)
    MemoryStorage,
    MemoryUnitOfWork,
    MemoryUnitOfWorkFactory,
)


class ScriptedChatModel:
    """Returns pre-scripted JSON payloads and records every prompt it receives."""

    def __init__(self, *responses: dict[str, Any] | Exception, model: str = "gpt-4.1-mini") -> None:
        self._responses = list(responses)
        self._model = model
        self.calls: list[dict[str, Any]] = []

    @property
    def model(self) -> str:
        return self._model

    async def complete_json(
        self,
        *,
        system: str,
        user: str,
        schema_name: str,
        schema: dict[str, Any],
        max_output_tokens: int,
    ) -> ChatResult:
        self.calls.append({"system": system, "user": user, "schema_name": schema_name})
        if not self._responses:
            raise AssertionError("ScriptedChatModel ran out of responses")
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return ChatResult(
            response, TokenUsage(self._model, prompt_tokens=1000, completion_tokens=100)
        )


class FlakyEmbeddingProvider:
    """Wraps a provider and fails the first ``failures`` document-embedding calls."""

    def __init__(self, inner: Any, failures: int) -> None:
        self._inner = inner
        self.failures = failures

    @property
    def model(self) -> str:
        return str(self._inner.model)

    @property
    def dimensions(self) -> int:
        return int(self._inner.dimensions)

    async def embed_documents(self, texts: Sequence[str]) -> EmbeddingResult:
        if self.failures > 0:
            self.failures -= 1
            raise ProviderError("simulated 503 from provider")
        result: EmbeddingResult = await self._inner.embed_documents(texts)
        return result

    async def embed_query(self, text: str) -> EmbeddingResult:
        result: EmbeddingResult = await self._inner.embed_query(text)
        return result
