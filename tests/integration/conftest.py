"""Integration fixtures: a real PostgreSQL + pgvector database.

Set TEST_DATABASE_URL (e.g. postgresql+asyncpg://rag:rag@localhost:5433/rag_test) and run
``docker compose up -d postgres``. The schema is rebuilt with Alembic once per session.
Tests are skipped, with a reason, when no database is configured or reachable.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.container import Container, build_container
from app.infrastructure.database.repositories import SqlUnitOfWork
from app.infrastructure.database.session import create_engine, create_session_factory
from tests.conftest import make_settings
from tests.fakes import MemoryStorage

DB_URL = os.environ.get("TEST_DATABASE_URL")
ROOT = Path(__file__).resolve().parents[2]
DIMENSIONS = 1536  # must match the migration (EMBEDDING_DIMENSIONS default)


def _reachable(url: str) -> str | None:
    async def probe() -> None:
        engine = create_async_engine(url)
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        finally:
            await engine.dispose()

    try:
        asyncio.run(asyncio.wait_for(probe(), timeout=5))
        return None
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"


@pytest.fixture(scope="session")
def database_url() -> str:
    if not DB_URL:
        pytest.skip("TEST_DATABASE_URL not set: PostgreSQL integration tests skipped")
    problem = _reachable(DB_URL)
    if problem:
        pytest.skip(f"TEST_DATABASE_URL unreachable ({problem})")

    async def reset() -> None:
        engine = create_async_engine(DB_URL)
        async with engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
        await engine.dispose()

    asyncio.run(reset())
    env = {**os.environ, "DATABASE_URL": DB_URL, "EMBEDDING_DIMENSIONS": str(DIMENSIONS)}
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env, check=True
    )
    return DB_URL


@pytest.fixture
async def pg_container(database_url: str) -> AsyncIterator[Container]:
    settings = make_settings(database_url=database_url, embedding_dimensions=DIMENSIONS)
    engine = create_engine(settings)
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE documents, chunks, query_logs CASCADE"))
    session_factory = create_session_factory(engine)
    container = build_container(
        settings,
        uow_factory=lambda: SqlUnitOfWork(session_factory, ef_search=80, iterative_scan=True),
        storage=MemoryStorage(),
    )
    container.engine = engine
    yield container
    await container.aclose()
