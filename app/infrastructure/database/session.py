"""Async engine / session factory.

Vector values are encoded by pgvector's SQLAlchemy ``Vector`` column type (text format,
``'[0.1,0.2,...]'``). Do not also call ``pgvector.asyncpg.register_vector`` on the
connection: that installs a binary codec which rejects the already-encoded text, so every
insert or similarity query would fail with "expected list or ndarray".
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings


def create_engine(settings: Settings) -> AsyncEngine:
    engine = create_async_engine(
        settings.database_url,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_pool_size,
        pool_pre_ping=True,
        connect_args={
            "server_settings": {
                "statement_timeout": str(settings.db_statement_timeout_ms),
                "application_name": settings.app_name,
            },
            "timeout": 10,
        },
    )

    return engine


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)
