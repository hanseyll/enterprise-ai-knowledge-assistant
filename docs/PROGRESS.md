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
| 7. Evaluation | Done | Dataset (32 q), retrieval + answer metrics, reports, CI gate; offline runs on the in-memory backend and on PostgreSQL + pgvector; run with OpenAI models + Ragas on PostgreSQL (2026-12-03) and threshold calibration for `text-embedding-3-small` |
| 8. Production | Done | JWT auth, roles, document ACL, rate limiting, request tracing, structured logs with redaction, Prometheus metrics, health checks, cost tracking + usage API |
| 9. Framework comparison | Done | LangChain LCEL pipeline over the same retriever; comparison doc |
| 10. Portfolio | Done | README, architecture diagrams, 9 ADRs, API docs, learning notes, screenshots, CI workflow. **Not pushed to GitHub** |

| 12. Public deployment | Done, live | Protections for public uploads (per-visitor identities, forced-private uploads, 24 h retention, daily quotas, per-IP demo sign-in limit), Neon URL handling, `render.yaml`, Render + Neon guide. Deployed to Render (free) + Neon (AWS us-east-1) at https://knowledge-assistant-szop.onrender.com with OpenAI models |
| 11. Web UI | Done (local) | React + TypeScript + Vite UI served by FastAPI; demo sign-in with server-defined personas, sample-corpus seed, uploads switch (ADR 0010). Verified in a browser; 17 Vitest tests; CI job; the Docker image builds and serves the UI. **Not deployed yet** |

## Test results (last run in the development environment)

Environment: Windows 11, Python 3.14.0, Docker Desktop 4.49 (engine 28.5.1), no OpenAI key.

```
pytest            -> 160 passed (with TEST_DATABASE_URL; 151 passed, 9 skipped without)
frontend          -> npm test: 19 passed (Vitest); npm run build (tsc strict + Vite) passes
ruff check .      -> All checks passed
ruff format       -> all files formatted
mypy (strict)     -> Success: no issues found in 58 source files
```

- PostgreSQL + pgvector integration suite (`tests/integration/test_postgres.py`, 8 tests):
  schema/HNSW index, cosine ordering, SQL ACL parity with the domain ACL, tsquery injection
  safety, metadata filters, `SKIP LOCKED` exclusive claims, lease recovery, end-to-end API on
  Postgres. **All 8 pass** against `pgvector/pgvector:pg17` (pgvector 0.8.7) from Docker
  Compose. Their first run failed 6 of 8 and exposed a real bug (see below). They also run
  in CI.
- Full Docker Compose stack (`docker compose up -d --build`): migrations applied, API
  healthy (`/health/ready`: database ok, redis ok), worker polling. `scripts/demo.py`
  against it: 10 documents ingested **through the worker queue**, cited answers, abstention,
  ACL check passed both ways, usage logged.
- Web UI checked by hand in a browser (desktop 1280x800, mobile 375x812, light and dark),
  served by FastAPI from `frontend/dist`. Carol (sales) gets the price with a citation and
  Bob (finance) gets "insufficient evidence" for the same question. A citation opens its
  document with the cited chunk highlighted; Bob opening Carol's citation gets a clear
  "not available" message (the API returns 404). Alice uploaded a file via drag and drop
  and it reached Ready. Usage logged the query. The Vite dev proxy works.
- Render rehearsal: the Docker image run with `render.yaml`'s command and environment
  (`ENVIRONMENT=production`, OpenAI providers, inline ingestion, all upload protections)
  against a fresh Postgres database given as a Neon-style `postgresql://…?sslmode=…&channel_binding=…`
  URL. Verified: the production guards pass, migrations run, the URL is converted for
  asyncpg, `/health/ready` reports the database, the UI is served, each demo sign-in gets
  its own identity, an upload sent as "tenant" is stored private and is invisible to a
  second Alice, `/v1/info` reports the policy, the per-IP sign-in limit allows 30 and
  rejects the 31st (and trusts `X-Forwarded-For` as configured), startup takes ~2 s.
  **Not verified:** any answer from OpenAI. The key in `.env` authenticates, but the
  account returns `429 insufficient_quota` (no credit). Locally, Docker traffic to OpenAI
  also had to trust the Kaspersky HTTPS-scanning root (a property of this PC, not the app).
- Live deployment (Render free + Neon, 2026-12-02): `/health/ready` reports the database,
  the 10 sample documents reach `ready` with `text-embedding-3-small`, and with
  `gpt-4.1-mini` the same question gives Carol (sales) "199 USD per user per month" cited
  from *Product Pricing 2026* (1,125 tokens, ~$0.0005, 1.3 s) while Bob (finance) gets an
  abstention with no sources. The first deploy failed on the start command (see bugs).
  Documents that exhausted their retries while the account had no credit recovered after
  credit was added and the service was restarted, as designed.
- End-to-end run over HTTP (uvicorn, in-memory backend, offline providers) with
  `scripts/demo.py`: 10 documents ingested, cited answers, abstention on an unanswerable
  question, ACL check passed (restricted pricing doc hidden from a viewer without the
  group, visible to a `sales` member), usage logged.

## Bugs found and fixed through verification

- **First Render deploy exited with status 127**: `render.yaml` used
  `dockerCommand: sh -c "alembic upgrade head && exec uvicorn …"`, but Render does not
  parse shell quotes there, so `sh` looked for a program named after the whole string.
  The local rehearsal had passed the command through `docker run`, which hides this. The
  command now lives in `scripts/start-web.sh` (copied into the image) and Render runs
  `sh ./start-web.sh`.
- **Inline mode never retried transient failures** (found in the Render rehearsal): a
  provider error scheduled a retry, but only the separate worker process polls the queue,
  so with `INGESTION_MODE=inline` documents stayed `pending` forever. The API now runs the
  same queue poller in inline mode.
- **The sample corpus could not recover from a failed first start**: seeding skipped
  documents that already existed, so ones that ended `failed` (e.g. no OpenAI credit yet)
  stayed failed, and on an ephemeral disk their stored files were gone too. Seeding now
  restores the file from the corpus and re-queues failed sample documents. A missing
  stored file is now a permanent, clearly worded failure instead of three retries of an
  "internal error".
- **Seeding blocked startup** (~40 s with failing embedding calls, potentially minutes if
  the provider hangs), long enough to fail a platform health check. It now runs in the
  background; startup takes ~2 s.
- **Every vector write and similarity query failed on PostgreSQL**: the engine registered
  pgvector's asyncpg binary codec *and* used pgvector's SQLAlchemy `Vector` type, which
  had already encoded the value as text ("expected list or ndarray"). The codec
  registration was removed. Only the integration suite could catch this; the in-memory
  backend never touches asyncpg.
- **Docker Compose ran API and worker on the in-memory backend**: `.env` (written for
  local runs) set `DATABASE_BACKEND=memory`, and Compose passed it through. The worker
  would never have seen the API's jobs. Compose now pins `DATABASE_BACKEND=postgres`.
- **`docker compose up --build` failed**: three services built the same image tag in
  parallel and raced on export. Only `migrate` builds now; `api`/`worker` reuse the image.
- **Documentation misreported generation metrics**: answer rate / citation precision /
  prompt tokens had been copied from the threshold-0.25 run instead of the baseline.
  Corrected in EVALUATION.md and README.

- Blank `OPENAI_API_KEY=` in `.env` crashed startup (empty key treated as configured).
- Query-embedding tokens were double-counted in Prometheus.
- nDCG ideal ranking ignored how many relevant chunks exist (metric was understated).
- `SIMILARITY_THRESHOLD=0.25` silently disabled semantic retrieval with the hashing
  embedder: documented as a per-model calibration requirement.
- Machine-wide `JWT_SECRET` / `DATABASE_URL` variables leaked into tests: the suite now
  scrubs them.

## Remaining tasks (need resources not available in the build environment)

1. A larger, harder evaluation set: with real embeddings every mode reaches recall@5 =
   1.00 on the current 10 documents, so it no longer separates semantic, keyword, hybrid
   and rerank (docs/EVALUATION.md).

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
