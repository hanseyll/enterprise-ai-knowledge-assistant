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
