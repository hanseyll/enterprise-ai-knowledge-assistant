"""Session endpoints for the web UI: public service info, the caller's identity and the
optional demo sign-in (server-defined personas, see app/demo.py)."""

from __future__ import annotations

import secrets
from datetime import timedelta

from fastapi import APIRouter, Request

from app import __version__
from app.api.deps import ContainerDep, PrincipalDep, enforce_quota
from app.api.schemas import (
    DemoTokenRequest,
    DemoTokenResponse,
    MeOut,
    PersonaOut,
    ServiceInfo,
)
from app.core.config import ChatProviderName, EmbeddingProviderName, SearchMode
from app.core.security import create_access_token
from app.demo import PERSONAS, get_persona
from app.domain.errors import NotFoundError

router = APIRouter(prefix="/v1", tags=["session"])


@router.get("/info", response_model=ServiceInfo, summary="Public service capabilities")
async def info(container: ContainerDep) -> ServiceInfo:
    s = container.settings
    return ServiceInfo(
        version=__version__,
        environment=s.environment,
        embedding_model=container.embedder.model,
        chat_model=container.chat_model.model,
        offline_providers=(
            s.chat_provider is ChatProviderName.EXTRACTIVE
            or s.embedding_provider is EmbeddingProviderName.HASHING
        ),
        search_modes=list(SearchMode),
        default_search_mode=s.search_mode,
        uploads_enabled=s.uploads_enabled,
        max_upload_mb=s.max_upload_mb,
        uploads_private=s.uploads_force_private,
        upload_retention_hours=s.upload_retention_hours or None,
        uploads_per_day=s.uploads_per_user_per_day or None,
        demo_auth_enabled=s.demo_auth_enabled,
    )


@router.get("/me", response_model=MeOut, summary="Identity carried by the bearer token")
async def me(principal: PrincipalDep) -> MeOut:
    return MeOut(
        user_id=principal.user_id,
        tenant_id=principal.tenant_id,
        roles=sorted(str(r) for r in principal.roles),
        groups=sorted(principal.groups),
        can_upload=principal.can_write,
    )


def _require_demo(container: ContainerDep) -> None:
    if not container.settings.demo_auth_enabled:
        # 404, not 403: a deployment without demo sign-in has no such endpoint.
        raise NotFoundError("demo sign-in is not enabled")


@router.get("/demo/personas", response_model=list[PersonaOut], summary="Demo personas (if enabled)")
async def personas(container: ContainerDep) -> list[PersonaOut]:
    _require_demo(container)
    return [
        PersonaOut(
            id=p.id,
            name=p.name,
            title=p.title,
            description=p.description,
            roles=[str(r) for r in p.roles],
            groups=list(p.groups),
        )
        for p in PERSONAS
    ]


@router.post(
    "/demo/token",
    response_model=DemoTokenResponse,
    summary="Short-lived token for a demo persona (if enabled)",
)
async def demo_token(
    container: ContainerDep, body: DemoTokenRequest, request: Request
) -> DemoTokenResponse:
    _require_demo(container)
    persona = get_persona(body.persona)
    if persona is None:
        raise NotFoundError(f"unknown persona {body.persona!r}")
    settings = container.settings
    client_ip = request.client.host if request.client else "unknown"
    await enforce_quota(
        container,
        f"demo-token:{client_ip}",
        limit=settings.demo_tokens_per_ip_per_hour,
        window_seconds=3600,
        message="too many demo sign-ins from this address; try again later",
    )
    ttl = timedelta(minutes=settings.demo_token_ttl_minutes)
    token = create_access_token(
        settings,
        # One identity per sign-in: visitors share a persona's roles and groups, never its
        # documents or per-user quotas (ADR 0010).
        user_id=f"{persona.id}-{secrets.token_hex(4)}",
        tenant_id=settings.demo_tenant_id,
        roles=persona.roles,
        groups=persona.groups,
        ttl=ttl,
    )
    return DemoTokenResponse(
        access_token=token,
        expires_in=int(ttl.total_seconds()),
        persona=persona.id,
    )
