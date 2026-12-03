"""JWT bearer authentication.

Identity is delegated to an identity provider (Okta, Entra ID, Keycloak, Cognito...). The
service only *verifies* tokens: signature, expiry, issuer and audience, then maps claims to a
``Principal``. ``create_access_token`` exists for local development, tests and the demo
script; production deployments would swap HS256 for RS256/JWKS (docs/adr/0005).
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt

from app.core.config import Settings
from app.domain.entities import Principal, Role


class AuthenticationError(Exception):
    pass


def create_access_token(
    settings: Settings,
    *,
    user_id: str,
    tenant_id: str,
    roles: Iterable[Role | str],
    groups: Iterable[str] = (),
    ttl: timedelta = timedelta(hours=1),
) -> str:
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": user_id,
        "tid": tenant_id,
        "roles": sorted(str(Role(r)) for r in roles),
        "groups": sorted(groups),
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": now,
        "nbf": now,
        "exp": now + ttl,
    }
    return jwt.encode(payload, settings.jwt_secret.get_secret_value(), settings.jwt_algorithm)


def decode_access_token(settings: Settings, token: str) -> Principal:
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=[settings.jwt_algorithm],  # pinned: blocks alg=none / alg confusion
            audience=settings.jwt_audience,
            issuer=settings.jwt_issuer,
            options={"require": ["exp", "sub", "iss", "aud"]},
            leeway=30,
        )
    except jwt.PyJWTError as exc:
        raise AuthenticationError(f"invalid token: {type(exc).__name__}") from exc

    tenant_id = claims.get("tid")
    if not isinstance(tenant_id, str) or not tenant_id:
        raise AuthenticationError("token has no tenant")
    roles: set[Role] = set()
    for raw in claims.get("roles", []):
        try:
            roles.add(Role(raw))
        except ValueError:
            continue  # unknown roles grant nothing
    if not roles:
        raise AuthenticationError("token grants no known role")
    groups = claims.get("groups", [])
    return Principal(
        user_id=str(claims["sub"]),
        tenant_id=tenant_id,
        roles=frozenset(roles),
        groups=frozenset(str(g) for g in groups) if isinstance(groups, list) else frozenset(),
    )
