"""FastAPI dependencies: container access, authentication, rate limiting."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.container import Container
from app.core.security import AuthenticationError, decode_access_token
from app.domain.entities import Principal
from app.domain.errors import RateLimitExceededError

_bearer = HTTPBearer(auto_error=False, description="JWT issued by the identity provider")


def get_container(request: Request) -> Container:
    container: Container = request.app.state.container
    return container


ContainerDep = Annotated[Container, Depends(get_container)]


async def get_principal(
    container: ContainerDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError("missing bearer token")
    return decode_access_token(container.settings, credentials.credentials)


PrincipalDep = Annotated[Principal, Depends(get_principal)]


async def rate_limit(container: ContainerDep, principal: PrincipalDep, response: Response) -> None:
    """Per-user limit protecting LLM spend. Keyed by tenant+user, never by IP: corporate
    users commonly share egress IPs."""
    decision = await container.rate_limiter.hit(
        f"{principal.tenant_id}:{principal.user_id}",
        limit=container.settings.rate_limit_per_minute,
        window_seconds=60,
    )
    response.headers["X-RateLimit-Limit"] = str(decision.limit)
    response.headers["X-RateLimit-Remaining"] = str(decision.remaining)
    if not decision.allowed:
        raise RateLimitExceededError(decision.retry_after_seconds)


RateLimited = Depends(rate_limit)


_DAY = 24 * 3600


async def enforce_quota(
    container: Container, key: str, *, limit: int, window_seconds: int, message: str
) -> None:
    """Count one unit against ``key``; 429 with ``message`` once ``limit`` is used up.

    ``limit=0`` disables the quota. Windows are fixed (they reset on the clock boundary,
    UTC midnight for daily quotas), which is what a spend ceiling needs.
    """
    if limit <= 0:
        return
    decision = await container.rate_limiter.hit(
        f"quota:{key}", limit=limit, window_seconds=window_seconds
    )
    if not decision.allowed:
        raise RateLimitExceededError(decision.retry_after_seconds, message)


async def daily_query_quota(container: ContainerDep, principal: PrincipalDep) -> None:
    """Deployment-wide daily ceiling on retrieval/generation calls (LLM spend)."""
    del principal  # authenticated first: anonymous calls must not burn the shared budget
    await enforce_quota(
        container,
        "queries:all",
        limit=container.settings.daily_query_cap,
        window_seconds=_DAY,
        message="the demo's daily question budget is used up; try again tomorrow",
    )


DailyQueryQuota = Depends(daily_query_quota)


async def charge_upload_quotas(container: Container, principal: Principal) -> None:
    """Called by the upload route once the request is known to be acceptable."""
    s = container.settings
    await enforce_quota(
        container,
        f"uploads:{principal.tenant_id}:{principal.user_id}",
        limit=s.uploads_per_user_per_day,
        window_seconds=_DAY,
        message=f"upload limit reached ({s.uploads_per_user_per_day} per day)",
    )
    await enforce_quota(
        container,
        "uploads:all",
        limit=s.daily_upload_cap,
        window_seconds=_DAY,
        message="the demo's daily upload budget is used up; try again tomorrow",
    )
