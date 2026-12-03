from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Response, status
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text

from app.api.deps import ContainerDep

router = APIRouter(tags=["operations"])


@router.get("/health/live", summary="Liveness: the process is up")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready", summary="Readiness: dependencies reachable")
async def ready(container: ContainerDep, response: Response) -> dict[str, Any]:
    checks: dict[str, str] = {}
    if container.engine is not None:
        try:
            async with asyncio.timeout(3), container.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
                has_vector = await conn.scalar(
                    text("SELECT count(*) FROM pg_extension WHERE extname = 'vector'")
                )
            checks["database"] = "ok" if has_vector else "pgvector extension missing"
        except Exception as exc:
            checks["database"] = f"error: {type(exc).__name__}"
    if container.redis is not None:
        try:
            async with asyncio.timeout(2):
                await container.redis.ping()
            checks["redis"] = "ok"
        except Exception as exc:
            checks["redis"] = f"error: {type(exc).__name__}"
    healthy = all(v == "ok" for v in checks.values())
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "ok" if healthy else "degraded", "checks": checks}


@router.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
