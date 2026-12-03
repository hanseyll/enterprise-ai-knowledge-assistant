"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api import middleware
from app.api.routes import documents, health, query, session
from app.api.spa import install_spa
from app.container import Container, build_container
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.demo import seed_sample_corpus

log = structlog.get_logger(__name__)


async def _check_vector_dimensions(container: Container) -> None:
    """Fail fast if the configured embedding model does not fit the pgvector column."""
    try:
        async with container.uow_factory() as uow:
            column_dims = await uow.chunks.embedding_dimensions()
    except Exception as exc:
        log.warning("startup.vector_check_skipped", error=str(exc))
        return
    if column_dims is not None and column_dims != container.embedder.dimensions:
        raise RuntimeError(
            f"embedding provider produces {container.embedder.dimensions}-d vectors but the "
            f"chunks.embedding column is vector({column_dims}); see docs/adr/0002"
        )


def create_app(settings: Settings | None = None, container: Container | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, json=settings.log_json)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        owned = container is None
        app.state.container = container or build_container(settings)
        if owned:
            await _check_vector_dimensions(app.state.container)
        if settings.demo_seed_corpus:
            await seed_sample_corpus(app.state.container)
        log.info(
            "startup",
            environment=settings.environment,
            embedding_model=app.state.container.embedder.model,
            chat_model=app.state.container.chat_model.model,
        )
        yield
        if owned:
            await app.state.container.aclose()

    app = FastAPI(
        title="Enterprise AI Knowledge Assistant",
        version=__version__,
        description=(
            "Retrieval-Augmented Generation over your organization's documents with "
            "document-level access control and verifiable citations."
        ),
        lifespan=lifespan,
    )
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["GET", "POST", "DELETE"],
            expose_headers=["X-Request-ID", "X-RateLimit-Limit", "X-RateLimit-Remaining"],
            allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        )
    middleware.install(app)
    app.include_router(health.router)
    app.include_router(documents.router)
    app.include_router(query.router)
    app.include_router(session.router)
    # Last: the UI's catch-all route must not shadow any API route.
    if settings.frontend_dist is not None and install_spa(app, settings.frontend_dist):
        log.info("ui.mounted", path=str(settings.frontend_dist))
    return app


app = create_app()
