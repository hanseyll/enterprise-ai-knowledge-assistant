from __future__ import annotations

import os
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx
import pytest

# Hermetic defaults for every test, set before app modules read settings.
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault("EMBEDDING_PROVIDER", "hashing")
os.environ.setdefault("CHAT_PROVIDER", "extractive")
os.environ.setdefault("LOG_JSON", "false")
os.environ.setdefault("LOG_LEVEL", "WARNING")
# Never let machine-wide variables (e.g. another project's DATABASE_URL or JWT_SECRET)
# leak into tests. Integration tests use TEST_DATABASE_URL explicitly.
for _var in ("OPENAI_API_KEY", "REDIS_URL", "DATABASE_URL", "JWT_SECRET", "PRICING_OVERRIDES"):
    os.environ.pop(_var, None)

from app.container import Container, build_container  # noqa: E402
from app.core.config import IngestionMode, Settings  # noqa: E402
from app.core.security import create_access_token  # noqa: E402
from app.domain.entities import Principal, Role  # noqa: E402
from app.main import create_app  # noqa: E402
from tests.fakes import MemoryStorage, MemoryUnitOfWorkFactory  # noqa: E402

TEST_DIMENSIONS = 256


def make_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "environment": "test",
        "embedding_provider": "hashing",
        "chat_provider": "extractive",
        "embedding_dimensions": TEST_DIMENSIONS,
        "ingestion_mode": IngestionMode.INLINE,
        "chunk_size_tokens": 120,
        "chunk_overlap_tokens": 20,
        "similarity_threshold": 0.05,
        "rate_limit_per_minute": 1000,
        "log_json": False,
        "redis_url": None,
        "frontend_dist": None,  # tests never depend on a local UI build
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


@pytest.fixture
def settings() -> Settings:
    return make_settings()


@pytest.fixture
def uow_factory() -> MemoryUnitOfWorkFactory:
    return MemoryUnitOfWorkFactory()


@pytest.fixture
def container(settings: Settings, uow_factory: MemoryUnitOfWorkFactory) -> Container:
    return build_container(settings, uow_factory=uow_factory, storage=MemoryStorage())


@pytest.fixture
async def client(container: Container) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(container.settings, container=container)
    app.state.container = container  # ASGITransport does not run the lifespan
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


TokenFactory = Callable[..., dict[str, str]]


@pytest.fixture
def auth(settings: Settings) -> TokenFactory:
    def _headers(
        user: str = "alice",
        tenant: str = "acme",
        roles: tuple[str, ...] = ("editor",),
        groups: tuple[str, ...] = (),
    ) -> dict[str, str]:
        token = create_access_token(
            settings, user_id=user, tenant_id=tenant, roles=roles, groups=groups
        )
        return {"Authorization": f"Bearer {token}"}

    return _headers


def principal(
    user: str = "alice",
    tenant: str = "acme",
    roles: tuple[Role, ...] = (Role.EDITOR,),
    groups: tuple[str, ...] = (),
) -> Principal:
    return Principal(user, tenant, frozenset(roles), frozenset(groups))
