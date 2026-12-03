"""Composition root: the only place that knows which adapter implements which port."""

from __future__ import annotations

from dataclasses import dataclass

import openai
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine

from app.application.documents import DocumentService
from app.application.ingestion import IngestionService
from app.application.pricing import CostCalculator
from app.application.processing.chunker import Chunker
from app.application.rag import RagService
from app.application.retrieval import RetrievalService
from app.core.config import ChatProviderName, DatabaseBackend, EmbeddingProviderName, Settings
from app.domain.ports import (
    Cache,
    ChatModel,
    EmbeddingProvider,
    FileStorage,
    RateLimiter,
    Tokenizer,
    UnitOfWorkFactory,
)
from app.infrastructure.cache import MemoryCache, MemoryRateLimiter, RedisCache, RedisRateLimiter
from app.infrastructure.document_processing.extractors import extractor_for
from app.infrastructure.document_processing.tokenizer import build_tokenizer
from app.infrastructure.embeddings.providers import (
    CachedQueryEmbeddingProvider,
    HashingEmbeddingProvider,
    OpenAIEmbeddingProvider,
)
from app.infrastructure.llm.chat_models import ExtractiveChatModel, OpenAIChatModel
from app.infrastructure.storage import LocalFileStorage


@dataclass(slots=True)
class Container:
    settings: Settings
    uow_factory: UnitOfWorkFactory
    storage: FileStorage
    tokenizer: Tokenizer
    embedder: EmbeddingProvider
    chat_model: ChatModel
    cache: Cache
    rate_limiter: RateLimiter
    costs: CostCalculator
    documents: DocumentService
    ingestion: IngestionService
    retrieval: RetrievalService
    rag: RagService
    engine: AsyncEngine | None = None
    redis: Redis | None = None
    openai_client: openai.AsyncOpenAI | None = None

    async def aclose(self) -> None:
        if self.openai_client is not None:
            await self.openai_client.close()
        if self.redis is not None:
            await self.redis.aclose()
        if self.engine is not None:
            await self.engine.dispose()


def build_container(
    settings: Settings,
    *,
    uow_factory: UnitOfWorkFactory | None = None,
    embedder: EmbeddingProvider | None = None,
    chat_model: ChatModel | None = None,
    storage: FileStorage | None = None,
) -> Container:
    """Wire adapters from settings. Tests pass in-memory/fake adapters via keyword args."""
    engine: AsyncEngine | None = None
    factory: UnitOfWorkFactory
    if uow_factory is not None:
        factory = uow_factory
    elif settings.database_backend is DatabaseBackend.MEMORY:
        from app.infrastructure.memory import MemoryStorage, MemoryUnitOfWorkFactory

        factory = MemoryUnitOfWorkFactory()
        storage = storage or MemoryStorage()
    else:
        from app.infrastructure.database.repositories import SqlUnitOfWork
        from app.infrastructure.database.session import create_engine, create_session_factory

        engine = create_engine(settings)
        session_factory = create_session_factory(engine)

        def _sql_uow() -> SqlUnitOfWork:
            return SqlUnitOfWork(
                session_factory,
                ef_search=settings.hnsw_ef_search,
                iterative_scan=settings.hnsw_iterative_scan,
            )

        factory = _sql_uow

    tokenizer = build_tokenizer(settings.tokenizer_encoding)

    openai_client: openai.AsyncOpenAI | None = None
    if settings.openai_api_key is not None:
        openai_client = openai.AsyncOpenAI(
            api_key=settings.openai_api_key.get_secret_value(),
            base_url=settings.openai_base_url,
            timeout=settings.openai_timeout_seconds,
            max_retries=settings.openai_max_retries,  # exponential backoff on 408/409/429/5xx
        )

    if embedder is None:
        if settings.embedding_provider is EmbeddingProviderName.OPENAI:
            assert openai_client is not None  # enforced by Settings validation
            embedder = OpenAIEmbeddingProvider(
                openai_client,
                model=settings.embedding_model,
                dimensions=settings.embedding_dimensions,
                batch_size=settings.embedding_batch_size,
            )
        else:
            embedder = HashingEmbeddingProvider(
                dimensions=settings.embedding_dimensions, tokenizer=tokenizer
            )

    if chat_model is None:
        if settings.chat_provider is ChatProviderName.OPENAI:
            assert openai_client is not None
            chat_model = OpenAIChatModel(
                openai_client, model=settings.chat_model, temperature=settings.chat_temperature
            )
        else:
            chat_model = ExtractiveChatModel(tokenizer)

    redis: Redis | None = None
    cache: Cache
    rate_limiter: RateLimiter
    if settings.redis_url:
        redis = Redis.from_url(settings.redis_url, socket_timeout=2, socket_connect_timeout=2)
        cache, rate_limiter = RedisCache(redis), RedisRateLimiter(redis)
    else:
        cache, rate_limiter = MemoryCache(), MemoryRateLimiter()

    query_embedder = CachedQueryEmbeddingProvider(
        embedder, cache, ttl_seconds=settings.query_embedding_cache_ttl_seconds
    )
    storage = storage or LocalFileStorage(settings.storage_dir)
    costs = CostCalculator(settings.pricing_overrides)

    retrieval = RetrievalService(
        uow_factory=factory,
        embedder=query_embedder,
        chat_model=chat_model,
        candidate_k=settings.retrieval_candidate_k,
        rrf_k=settings.rrf_k,
    )
    return Container(
        settings=settings,
        uow_factory=factory,
        storage=storage,
        tokenizer=tokenizer,
        embedder=embedder,
        chat_model=chat_model,
        cache=cache,
        rate_limiter=rate_limiter,
        costs=costs,
        documents=DocumentService(
            uow_factory=factory, storage=storage, max_upload_bytes=settings.max_upload_bytes
        ),
        ingestion=IngestionService(
            uow_factory=factory,
            storage=storage,
            embedder=embedder,
            chunker=Chunker(
                tokenizer,
                chunk_size=settings.chunk_size_tokens,
                overlap=settings.chunk_overlap_tokens,
            ),
            extractor_for=extractor_for,
            max_attempts=settings.worker_max_attempts,
            lease_seconds=settings.worker_lease_seconds,
        ),
        retrieval=retrieval,
        rag=RagService(
            retrieval=retrieval,
            chat_model=chat_model,
            tokenizer=tokenizer,
            costs=costs,
            uow_factory=factory,
            max_context_tokens=settings.max_context_tokens,
            max_output_tokens=settings.chat_max_output_tokens,
            max_question_chars=settings.max_question_chars,
            embedding_model=embedder.model,
        ),
        engine=engine,
        redis=redis,
        openai_client=openai_client,
    )
