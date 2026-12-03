"""Embedding provider adapters: OpenAI, deterministic hashing (offline), and a query cache."""

from __future__ import annotations

import array
import hashlib
import itertools
import math
import re
from collections import Counter
from collections.abc import Sequence

import openai
import structlog

from app.domain.entities import TokenUsage
from app.domain.errors import ProviderError
from app.domain.ports import Cache, EmbeddingProvider, EmbeddingResult, Tokenizer

log = structlog.get_logger(__name__)


class OpenAIEmbeddingProvider:
    """OpenAI Embeddings API.

    * Batches inputs (one request per ``batch_size`` texts) to cut round trips.
    * ``dimensions`` uses Matryoshka truncation supported by text-embedding-3-* models, so the
      vector size is an explicit, validated contract with the pgvector column.
    * Retries (429/5xx/timeouts, exponential backoff) and timeouts are configured on the SDK
      client; failures surface as ``ProviderError``.
    """

    def __init__(
        self, client: openai.AsyncOpenAI, *, model: str, dimensions: int, batch_size: int
    ) -> None:
        self._client = client
        self._model = model
        self._dimensions = dimensions
        self._batch_size = batch_size

    @property
    def model(self) -> str:
        return self._model

    @property
    def dimensions(self) -> int:
        return self._dimensions

    async def embed_documents(self, texts: Sequence[str]) -> EmbeddingResult:
        vectors: list[list[float]] = []
        prompt_tokens = 0
        for start in range(0, len(texts), self._batch_size):
            batch = list(texts[start : start + self._batch_size])
            try:
                response = await self._client.embeddings.create(
                    model=self._model,
                    input=batch,
                    dimensions=self._dimensions
                    if self._model.startswith("text-embedding-3")
                    else openai.omit,
                )
            except openai.APIError as exc:
                raise ProviderError(f"embedding request failed: {type(exc).__name__}") from exc
            ordered = sorted(response.data, key=lambda item: item.index)
            vectors.extend(list(item.embedding) for item in ordered)
            prompt_tokens += response.usage.prompt_tokens
        for vector in vectors:
            if len(vector) != self._dimensions:
                raise ProviderError(
                    f"embedding dimension mismatch: got {len(vector)}, expected {self._dimensions}"
                )
        return EmbeddingResult(vectors, TokenUsage(self._model, prompt_tokens=prompt_tokens))

    async def embed_query(self, text: str) -> EmbeddingResult:
        return await self.embed_documents([text])


_WORD = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "has",
        "have",
        "how",
        "i",
        "if",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "our",
        "should",
        "that",
        "the",
        "their",
        "them",
        "they",
        "this",
        "to",
        "was",
        "we",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
        "you",
        "your",
    ]
)


class HashingEmbeddingProvider:
    """Deterministic, offline embedding via signed feature hashing of unigrams + bigrams.

    It captures *lexical* overlap only (no synonyms, no semantics), which makes it a fair
    baseline and lets the whole pipeline, tests and the evaluation harness run without an API
    key. Vectors are L2-normalised so cosine similarity == dot product, as with OpenAI.
    """

    def __init__(self, *, dimensions: int, tokenizer: Tokenizer | None = None) -> None:
        self._dimensions = dimensions
        self._tokenizer = tokenizer

    @property
    def model(self) -> str:
        return f"hashing-v1-{self._dimensions}"

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def embed(self, text: str) -> list[float]:
        words = [w for w in _WORD.findall(text.lower()) if w not in _STOPWORDS]
        features = Counter(words)
        features.update(f"{a}_{b}" for a, b in itertools.pairwise(words))
        vector = [0.0] * self._dimensions
        for feature, tf in features.items():
            digest = hashlib.blake2b(feature.encode(), digest_size=8).digest()
            bucket = int.from_bytes(digest[:4], "little") % self._dimensions
            sign = 1.0 if digest[4] & 1 else -1.0
            vector[bucket] += sign * (1.0 + math.log(tf))
        norm = math.sqrt(sum(v * v for v in vector))
        return [v / norm for v in vector] if norm else vector

    def _usage(self, texts: Sequence[str]) -> TokenUsage:
        tokens = sum(self._tokenizer.count(t) for t in texts) if self._tokenizer else 0
        return TokenUsage(self.model, prompt_tokens=tokens)

    async def embed_documents(self, texts: Sequence[str]) -> EmbeddingResult:
        return EmbeddingResult([self.embed(t) for t in texts], self._usage(texts))

    async def embed_query(self, text: str) -> EmbeddingResult:
        return await self.embed_documents([text])


class CachedQueryEmbeddingProvider:
    """Caches *query* embeddings (Redis in production).

    Justification: embeddings are a pure function of (model, dimensions, text); repeated and
    popular questions are common in enterprise assistants, and a cache hit removes a network
    round trip (~100-300 ms) and its cost. Document embeddings are not cached: they are
    persisted in pgvector already. Cache failures degrade to a provider call, never an error.
    """

    def __init__(self, inner: EmbeddingProvider, cache: Cache, *, ttl_seconds: int) -> None:
        self._inner = inner
        self._cache = cache
        self._ttl = ttl_seconds

    @property
    def model(self) -> str:
        return self._inner.model

    @property
    def dimensions(self) -> int:
        return self._inner.dimensions

    async def embed_documents(self, texts: Sequence[str]) -> EmbeddingResult:
        return await self._inner.embed_documents(texts)

    async def embed_query(self, text: str) -> EmbeddingResult:
        digest = hashlib.sha256(text.encode()).hexdigest()
        key = f"emb:v1:{self.model}:{self.dimensions}:{digest}"
        try:
            cached = await self._cache.get(key)
        except Exception as exc:  # cache is an optimisation, never a dependency
            log.warning("embedding_cache.get_failed", error=str(exc))
            cached = None
        if cached is not None:
            values = array.array("f")
            values.frombytes(cached)
            return EmbeddingResult([list(values)], TokenUsage(self.model))  # zero tokens billed
        result = await self._inner.embed_query(text)
        try:
            await self._cache.set(key, array.array("f", result.vectors[0]).tobytes(), self._ttl)
        except Exception as exc:
            log.warning("embedding_cache.set_failed", error=str(exc))
        return result
