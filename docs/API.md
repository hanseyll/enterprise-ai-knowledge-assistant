# API reference

Interactive OpenAPI docs: `http://localhost:8000/docs` (Swagger UI) and `/openapi.json`.
All `/v1` endpoints require `Authorization: Bearer <JWT>`. Every response carries
`X-Request-ID` (an incoming valid id is propagated, otherwise one is generated). Rate-limited
endpoints return `X-RateLimit-Limit` / `X-RateLimit-Remaining`, and `429` + `Retry-After`.

## Authentication

JWT claims: `sub` (user id), `tid` (tenant id), `roles` (`viewer` | `editor` | `admin`),
`groups` (list), `iss`, `aud`, `exp`. For local use:

```powershell
python scripts/create_token.py --user alice --tenant acme --roles editor --groups finance
```

## Endpoints

| Method | Path | Role | Description |
|---|---|---|---|
| GET | `/health/live` | - | Liveness |
| GET | `/health/ready` | - | Readiness: database (incl. pgvector extension) and Redis |
| GET | `/metrics` | - | Prometheus metrics (restrict at the ingress in production) |
| POST | `/v1/documents` | editor, admin | Multipart upload: `file`, optional `title`, `visibility` (`private`/`tenant`/`restricted`), `allowed_groups`, `tags` (comma-separated). Returns **202** + document (status `pending`) |
| GET | `/v1/documents` | any | List visible documents; `status`, `limit` (<=200), `offset` |
| GET | `/v1/documents/{id}` | any | Metadata, status, attempts, error, chunk/page counts |
| GET | `/v1/documents/{id}/chunks` | any | Inspect chunks (content, tokens, pages, heading) |
| DELETE | `/v1/documents/{id}` | owner editor, admin | Delete document, chunks and blob. **204** |
| POST | `/v1/documents/{id}/reprocess` | owner editor, admin | Re-run ingestion. **202** |
| POST | `/v1/search` | any | Retrieval only (ranked chunks + scores), for debugging and evaluation |
| POST | `/v1/query` | any | Grounded answer with citations, usage and latency |
| GET | `/v1/usage` | any (`scope=tenant`: admin) | Queries, tokens, cost and latency per day/model |

### POST /v1/query

```json
{
  "question": "Who must approve an expense of 2,500 USD?",
  "top_k": 5,
  "mode": "hybrid",
  "similarity_threshold": 0.25,
  "rerank": false,
  "rewrite": false,
  "filters": {"tags": ["finance"], "document_ids": [], "content_types": []},
  "include_retrieved": false
}
```

Only `question` is required; omitted fields use server defaults. Unknown fields are rejected.

Response:

```json
{
  "answer": "Expenses above 1,000 USD need the manager and a director [S1].",
  "insufficient_evidence": false,
  "citations": [
    {"source_id": "S1", "document_id": "…", "document_title": "Expense Policy",
     "chunk_id": "…", "page_start": null, "page_end": null,
     "snippet": "Expenses up to 1,000 USD are approved by…", "score": 0.0328}
  ],
  "usage": {"total_tokens": 1460, "cost_usd": 0.00074,
            "by_model": [{"model": "gpt-4.1-mini", "prompt_tokens": 1250, "completion_tokens": 60, "cost_usd": 0.000596}]},
  "latency_ms": {"embedding": 120.4, "retrieval": 18.2, "generation": 950.1, "total": 1092.0},
  "prompt_version": "rag-v1",
  "flags": [],
  "request_id": "9f682bb4d1c94bb39222af95f2301310"
}
```

(Values illustrative of the shape; see `docs/screenshots/query-response.jpg` for a real
offline response.)

`flags` can contain `no_relevant_sources`, `invalid_citations_removed`,
`ungrounded_answer_suppressed`, `question_injection_suspected`, `source_injection_suspected`.

## Errors

```json
{"error": {"code": "not_found", "message": "document not found", "request_id": "…"}}
```

| HTTP | code |
|---|---|
| 401 | `unauthenticated` |
| 403 | `permission_denied` |
| 404 | `not_found` (also for resources in other tenants or not visible to the caller) |
| 409 | `duplicate_document` (+ `existing_document_id`), `invalid_state` |
| 413 | `file_too_large` |
| 415 | `unsupported_file_type` |
| 422 | `invalid_request`, `validation_failed`, `extraction_failed` |
| 429 | `rate_limited` |
| 502 | `provider_error` (upstream AI provider failed after retries) |

See `examples/requests.http` for ready-to-run requests.
