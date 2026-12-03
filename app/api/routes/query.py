from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app.api.deps import ContainerDep, DailyQueryQuota, PrincipalDep, RateLimited
from app.api.schemas import (
    QueryRequest,
    QueryResponse,
    SearchHit,
    SearchRequest,
    SearchResponse,
    UsageReport,
    UsageRow,
)
from app.application.rag import RagOptions
from app.core.logging import request_id_var
from app.domain.errors import PermissionDeniedError

router = APIRouter(prefix="/v1", tags=["knowledge"])


@router.post(
    "/search",
    response_model=SearchResponse,
    dependencies=[RateLimited, DailyQueryQuota],
    summary="Retrieval only: ranked chunks with scores (no LLM generation)",
)
async def search(
    body: SearchRequest, container: ContainerDep, principal: PrincipalDep
) -> SearchResponse:
    s = container.settings
    result = await container.retrieval.retrieve(
        principal,
        body.query,
        top_k=body.top_k or s.retrieval_top_k,
        mode=body.mode or s.search_mode,
        filters=body.filters.to_domain(),
        similarity_threshold=body.similarity_threshold
        if body.similarity_threshold is not None
        else s.similarity_threshold,
        rerank=body.rerank if body.rerank is not None else s.rerank_enabled,
        rewrite=body.rewrite if body.rewrite is not None else s.query_rewrite_enabled,
    )
    return SearchResponse(
        query=result.query,
        results=[SearchHit.of(c) for c in result.chunks],
        timings_ms=result.timings_ms,
    )


@router.post(
    "/query",
    response_model=QueryResponse,
    dependencies=[RateLimited, DailyQueryQuota],
    summary="Ask a question; returns a grounded answer with verifiable citations",
)
async def query(
    body: QueryRequest, container: ContainerDep, principal: PrincipalDep
) -> QueryResponse:
    s = container.settings
    options = RagOptions(
        top_k=body.top_k or s.retrieval_top_k,
        mode=body.mode or s.search_mode,
        similarity_threshold=body.similarity_threshold
        if body.similarity_threshold is not None
        else s.similarity_threshold,
        rerank=body.rerank if body.rerank is not None else s.rerank_enabled,
        rewrite=body.rewrite if body.rewrite is not None else s.query_rewrite_enabled,
        filters=body.filters.to_domain(),
    )
    request_id = request_id_var.get()
    answer = await container.rag.answer(principal, body.question, options, request_id=request_id)
    costs = {u.model: 0.0 for u in answer.usage}
    for u in answer.usage:
        costs[u.model] += container.costs.cost(u)
    return QueryResponse.of(
        answer, costs=costs, request_id=request_id, include_retrieved=body.include_retrieved
    )


@router.get("/usage", response_model=UsageReport, summary="Token consumption and estimated cost")
async def usage(
    container: ContainerDep,
    principal: PrincipalDep,
    days: Annotated[int, Query(ge=1, le=365)] = 30,
    scope: Annotated[Literal["me", "tenant"], Query()] = "me",
) -> UsageReport:
    if scope == "tenant" and not principal.is_admin:
        raise PermissionDeniedError("tenant-wide usage requires the admin role")
    until = datetime.now(UTC) + timedelta(seconds=1)
    since = until - timedelta(days=days)
    async with container.uow_factory() as uow:
        rows = await uow.query_logs.usage_summary(
            tenant_id=principal.tenant_id,
            user_id=None if scope == "tenant" else principal.user_id,
            since=since,
            until=until,
        )
    return UsageReport(
        scope=scope,
        since=since,
        until=until,
        rows=[UsageRow.model_validate(r, from_attributes=True) for r in rows],
        total_queries=sum(r.queries for r in rows),
        total_cost_usd=round(sum(r.cost_usd for r in rows), 6),
    )
