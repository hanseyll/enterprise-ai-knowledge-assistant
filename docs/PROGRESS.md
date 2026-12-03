# Progress report

Last updated: 2026-12-02. Verified status only: anything not executed is marked as such.

## Phase status

| Phase | Status | Notes |
|---|---|---|
| 1. Foundation | Done | Hexagonal layout, pinned deps, settings with production guards, Alembic migration, Dockerfile, Compose |
| 2. Document processing | Done | Validation (magic bytes, size, zip bomb), PDF/DOCX/TXT/MD extraction, normalization, token-aware chunking with overlap and section boundaries, async ingestion with retries |
| 3. Embeddings | Done | OpenAI adapter (batched, dimension contract), hashing offline embedder, query-embedding cache |
| 4. Retrieval | Done | pgvector HNSW semantic search, Postgres FTS keyword search, ACL + metadata filters in SQL, thresholds |
| 5. RAG | Done | Context packing, versioned prompts, strict structured outputs, citation verification, insufficient-evidence fallback |
| 6. Advanced RAG | Done | Hybrid RRF fusion, LLM listwise reranking, optional query rewriting |
| 7. Evaluation | Done (offline) | Dataset (32 q), retrieval + answer metrics, reports, CI gate. **Ragas run with real models not executed** (no API key) |
| 8. Production | Done | JWT auth, roles, document ACL, rate limiting, request tracing, structured logs with redaction, Prometheus metrics, health checks, cost tracking + usage API |
| 9. Framework comparison | Done | LangChain LCEL pipeline over the same retriever; comparison doc |
| 10. Portfolio | Done locally | README, architecture diagrams, 9 ADRs, API docs, learning notes, screenshots, CI workflow. **Not pushed to GitHub** |

## Test results (last run in the development environment)

Environment: Windows 11, Python 3.14.0, no Docker daemon, no OpenAI key.

```
pytest            -> 120 passed, 8 skipped
ruff check .      -> All checks passed
ruff format       -> all files formatted
mypy (strict)     -> Success: no issues found in 54 source files
```

- The 8 skipped tests are the PostgreSQL + pgvector integration suite
  (`tests/integration/test_postgres.py`): schema/HNSW index, cosine ordering, SQL ACL parity
  with the domain ACL, tsquery injection safety, metadata filters, `SKIP LOCKED` exclusive
  claims, lease recovery, end-to-end API on Postgres. They skip because `TEST_DATABASE_URL`
  is not set: Docker Desktop failed to start on the build machine. They run in CI (GitHub
  Actions `pgvector/pgvector:pg17` service). **They have never been executed yet.**
- End-to-end run over HTTP (uvicorn, in-memory backend, offline providers) with
  `scripts/demo.py`: 10 documents ingested, cited answers, abstention on an unanswerable
  question, ACL check passed (restricted pricing doc hidden from a viewer without the
  group, visible to a `sales` member), usage logged.

## Bugs found and fixed through verification

- Blank `OPENAI_API_KEY=` in `.env` crashed startup (empty key treated as configured).
- Query-embedding tokens were double-counted in Prometheus.
- nDCG ideal ranking ignored how many relevant chunks exist (metric was understated).
- `SIMILARITY_THRESHOLD=0.25` silently disabled semantic retrieval with the hashing
  embedder: documented as a per-model calibration requirement.
- Machine-wide `JWT_SECRET` / `DATABASE_URL` variables leaked into tests: the suite now
  scrubs them.

## Remaining tasks (need resources not available in the build environment)

1. Run `docker compose up -d --build` and the integration suite against real pgvector
   (`TEST_DATABASE_URL=postgresql+asyncpg://rag:rag@localhost:5433/rag_test pytest`).
2. Run the evaluation with OpenAI models and Ragas (`--ragas`) and publish the numbers
   next to the offline baseline; recalibrate `SIMILARITY_THRESHOLD` for
   `text-embedding-3-small`.
3. Create the GitHub repository and push (GitHub CLI not installed; no remote configured).

## Technical debt

- Semantic and keyword queries run sequentially in one session; could be one SQL round trip
  (CTEs) or two concurrent sessions.
- Keyword ranking uses `ts_rank` (no IDF); true BM25 (ParadeDB `pg_search`) would be stronger.
- Worker polls; `LISTEN/NOTIFY` would remove up to 2 s pickup latency.
- `FileStorage` has only a local-filesystem adapter (S3 adapter needed for multi-host).
- JWT uses HS256 shared secret; production should verify RS256 via the IdP's JWKS.
- In-memory rate limiter / cache are per-process (Redis is used when `REDIS_URL` is set).
- No streaming responses (SSE) for answers.
- Zero-downtime embedding-model migration (dual-write of chunks) not implemented (ADR 0002).

## Known limitations

- No OCR: scanned PDFs fail with an explicit error.
- Tables in PDFs are extracted as plain text lines.
- English full-text configuration; other languages need their own `regconfig`.
- Citation verification proves attribution to a provided source, not entailment.
- The offline extractive generator cannot reason or synthesise; it exists only for keyless
  runs and tests.

## Next steps

1. Execute the remaining tasks above.
2. Streaming answers (SSE) and conversation memory with standalone-question rewriting.
3. S3 storage adapter, RS256/JWKS verification, OpenTelemetry tracing.
4. Cross-encoder reranker (hosted or local) and an A/B comparison against LLM reranking.
5. Contextual-retrieval chunk headers generated by an LLM; parent-child chunk retrieval.
