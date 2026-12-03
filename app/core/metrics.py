"""Prometheus metrics. Exposed at GET /metrics."""

from __future__ import annotations

from prometheus_client import Counter, Histogram

from app.domain.entities import TokenUsage

HTTP_REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency",
    ["method", "route"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
)
RAG_STAGE_LATENCY = Histogram(
    "rag_stage_duration_seconds",
    "Latency of each RAG pipeline stage",
    ["stage"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
)
LLM_TOKENS = Counter("llm_tokens_total", "Tokens consumed", ["model", "kind", "direction"])
LLM_COST = Counter("llm_cost_usd_total", "Estimated provider cost in USD", ["model"])
RAG_ANSWERS = Counter("rag_answers_total", "RAG answers by outcome", ["outcome"])
INJECTION_FLAGS = Counter(
    "rag_prompt_injection_flags_total", "Heuristic prompt-injection detections", ["where"]
)
INGESTION_DOCUMENTS = Counter("ingestion_documents_total", "Ingestion outcomes", ["status"])
INGESTION_SECONDS = Histogram(
    "ingestion_duration_seconds",
    "End-to-end ingestion time per document",
    buckets=(0.1, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300),
)


def record_tokens(usage: TokenUsage, *, kind: str) -> None:
    """kind: ingestion_embedding | query_embedding | rewrite | rerank | generation."""
    if usage.prompt_tokens:
        LLM_TOKENS.labels(usage.model, kind, "input").inc(usage.prompt_tokens)
    if usage.completion_tokens:
        LLM_TOKENS.labels(usage.model, kind, "output").inc(usage.completion_tokens)


def record_cost(model: str, cost_usd: float) -> None:
    if cost_usd > 0:
        LLM_COST.labels(model).inc(cost_usd)
