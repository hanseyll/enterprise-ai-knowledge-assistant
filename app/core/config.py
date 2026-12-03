"""Application settings, loaded from environment variables (12-factor).

Secrets are typed as ``SecretStr`` so they never appear in ``repr()`` or logs.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_INSECURE_DEV_SECRET = "dev-insecure-change-me-0123456789abcdef"  # noqa: S105 - dev default, rejected in prod


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class EmbeddingProviderName(StrEnum):
    OPENAI = "openai"
    HASHING = "hashing"  # deterministic, offline; for tests, demos and CI


class ChatProviderName(StrEnum):
    OPENAI = "openai"
    EXTRACTIVE = "extractive"  # deterministic, offline; NOT an LLM


class SearchMode(StrEnum):
    SEMANTIC = "semantic"
    KEYWORD = "keyword"
    HYBRID = "hybrid"


class DatabaseBackend(StrEnum):
    POSTGRES = "postgres"
    MEMORY = "memory"  # single-process, non-durable: demos and offline evaluation only


class IngestionMode(StrEnum):
    WORKER = "worker"  # separate worker process claims jobs from Postgres
    INLINE = "inline"  # API process handles the job after responding (local dev)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- service ---
    app_name: str = "enterprise-ai-knowledge-assistant"
    environment: Environment = Environment.DEVELOPMENT
    log_level: str = "INFO"
    log_json: bool = True
    cors_origins: list[str] = Field(default_factory=list)

    # --- infrastructure ---
    database_backend: DatabaseBackend = DatabaseBackend.POSTGRES
    database_url: str = "postgresql+asyncpg://rag:rag@localhost:5433/rag"
    db_pool_size: int = 10
    db_statement_timeout_ms: int = 15_000
    redis_url: str | None = None
    storage_dir: Path = Path("./data/uploads")

    # --- auth ---
    jwt_secret: SecretStr = SecretStr(_INSECURE_DEV_SECRET)
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "enterprise-ai-knowledge-assistant"
    jwt_audience: str = "knowledge-api"

    # --- providers ---
    openai_api_key: SecretStr | None = None
    openai_base_url: str | None = None
    openai_timeout_seconds: float = 30.0
    openai_max_retries: int = 3

    embedding_provider: EmbeddingProviderName = EmbeddingProviderName.HASHING
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536
    embedding_batch_size: int = 64

    chat_provider: ChatProviderName = ChatProviderName.EXTRACTIVE
    chat_model: str = "gpt-4.1-mini"
    chat_temperature: float = 0.0
    chat_max_output_tokens: int = 800

    # --- ingestion ---
    ingestion_mode: IngestionMode = IngestionMode.INLINE
    max_upload_mb: int = 20
    chunk_size_tokens: int = 400
    chunk_overlap_tokens: int = 60
    tokenizer_encoding: str = "o200k_base"
    worker_poll_interval_seconds: float = 2.0
    worker_max_attempts: int = 3
    worker_lease_seconds: int = 300

    # --- retrieval / RAG ---
    search_mode: SearchMode = SearchMode.HYBRID
    retrieval_top_k: int = 5
    retrieval_candidate_k: int = 20
    similarity_threshold: float = 0.25
    rrf_k: int = 60
    rerank_enabled: bool = False
    query_rewrite_enabled: bool = False
    max_context_tokens: int = 3000
    max_question_chars: int = 2000
    hnsw_ef_search: int = 80
    hnsw_iterative_scan: bool = True

    # --- production controls ---
    rate_limit_per_minute: int = 60
    query_embedding_cache_ttl_seconds: int = 7 * 24 * 3600
    # JSON object: {"model": {"input": usd_per_1m, "output": usd_per_1m}}; merged over defaults.
    pricing_overrides: dict[str, dict[str, float]] = Field(default_factory=dict)

    # --- public demo / web UI ---
    # DEMO_AUTH_ENABLED exposes POST /v1/demo/token, which mints short-lived tokens for a
    # fixed set of server-defined personas (never for caller-chosen claims). It replaces an
    # identity provider for a public portfolio demo only; leave it off for real tenants.
    demo_auth_enabled: bool = False
    demo_tenant_id: str = "acme"
    demo_token_ttl_minutes: int = Field(default=60, ge=5, le=24 * 60)
    # Ingest data/sample_corpus into the demo tenant at startup (idempotent: SHA-256 dedup).
    demo_seed_corpus: bool = False
    demo_corpus_dir: Path = Path("./data/sample_corpus")
    # Allows turning uploads off for a public deployment (queries stay available).
    uploads_enabled: bool = True
    # Built web UI (frontend/dist). Served at / when the directory exists.
    frontend_dist: Path | None = Path("./frontend/dist")

    # --- public upload protections (0 = no limit / keep forever) ---
    # Every upload becomes visibility=private, whatever the form says: on a public demo one
    # visitor's file must never reach another visitor's answers.
    uploads_force_private: bool = False
    # Delete uploaded documents (not the seed corpus) older than this, rows and files.
    upload_retention_hours: int = Field(default=0, ge=0)
    upload_cleanup_interval_seconds: int = Field(default=600, ge=30)
    uploads_per_user_per_day: int = Field(default=0, ge=0)
    # Deployment-wide daily ceilings: a hard stop on spend whatever the number of visitors.
    daily_upload_cap: int = Field(default=0, ge=0)
    daily_query_cap: int = Field(default=0, ge=0)
    # Per client IP; behind a proxy run uvicorn with --proxy-headers (see docs/DEPLOYMENT.md).
    demo_tokens_per_ip_per_hour: int = Field(default=30, ge=0)

    @field_validator("openai_api_key", "openai_base_url", "redis_url", mode="before")
    @classmethod
    def _blank_is_unset(cls, value: object) -> object:
        """``OPENAI_API_KEY=`` in an env file means "not configured", not an empty key."""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("database_url", mode="after")
    @classmethod
    def _asyncpg_url(cls, value: str) -> str:
        """Accept the URLs hosted Postgres providers hand out (Neon, Render, Supabase).

        ``postgres://`` / ``postgresql://`` gain the asyncpg driver; libpq-only query
        parameters are translated (``sslmode`` -> ``ssl``) or dropped (``channel_binding``),
        since asyncpg rejects them.
        """
        scheme, sep, rest = value.partition("://")
        if not sep or scheme not in {"postgres", "postgresql", "postgresql+asyncpg"}:
            return value
        base, qsep, query = rest.partition("?")
        params: list[str] = []
        for pair in filter(None, query.split("&")):
            key, _, val = pair.partition("=")
            if key == "channel_binding":
                continue
            params.append(f"ssl={val}" if key == "sslmode" else pair)
        url = f"postgresql+asyncpg://{base}"
        return f"{url}?{'&'.join(params)}" if qsep and params else url

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @model_validator(mode="after")
    def _validate(self) -> Self:
        if self.chunk_overlap_tokens >= self.chunk_size_tokens:
            raise ValueError("chunk_overlap_tokens must be smaller than chunk_size_tokens")
        if self.retrieval_top_k > self.retrieval_candidate_k:
            raise ValueError("retrieval_top_k must be <= retrieval_candidate_k")
        uses_openai = (
            self.embedding_provider is EmbeddingProviderName.OPENAI
            or self.chat_provider is ChatProviderName.OPENAI
        )
        if uses_openai and self.openai_api_key is None:
            raise ValueError("OPENAI_API_KEY is required when an OpenAI provider is selected")
        if self.environment is Environment.PRODUCTION:
            secret = self.jwt_secret.get_secret_value()
            if secret == _INSECURE_DEV_SECRET or len(secret) < 32:
                raise ValueError(
                    "JWT_SECRET must be set to a strong value (>=32 chars) in production"
                )
            if self.database_backend is DatabaseBackend.MEMORY:
                raise ValueError("DATABASE_BACKEND=memory is not allowed in production")
            if self.chat_provider is ChatProviderName.EXTRACTIVE:
                raise ValueError(
                    "The extractive offline chat provider is not allowed in production"
                )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
