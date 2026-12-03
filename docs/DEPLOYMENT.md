# Deployment

## Local stack (Docker Compose)

```powershell
Copy-Item .env.example .env        # optionally set OPENAI_API_KEY and providers=openai
docker compose up -d --build       # postgres(pgvector) + redis + migrate + api + worker
docker compose ps
python scripts/demo.py             # end-to-end demo against http://localhost:8000
```

Services: `postgres` (host port 5433, also creates `rag_test` for integration tests),
`redis` (6380), one-shot `migrate` (`alembic upgrade head`), `api` (8000, `INGESTION_MODE=worker`),
`worker` (scale with `docker compose up -d --scale worker=3`).

Open http://localhost:8000 for the web UI. With the default `.env` demo sign-in is off,
so the UI asks for a token (`python scripts/create_token.py --roles editor`).

The image has three stages:
1. **ui** (Node 24): type-checks and builds `frontend/` into static files.
2. **build** (Python 3.12): installs the app into a venv and pre-downloads the tokenizer
   vocabulary, so no network is needed at runtime.
3. **runtime** (slim, non-root): copies the venv, the UI build (`frontend/dist`, served at
   `/`) and `data/sample_corpus` (for `DEMO_SEED_CORPUS`). No Node in the final image.
   `HEALTHCHECK` on `/health/live`.

Verified locally on Docker Desktop 4.49: `docker compose up -d --build` builds once
(`migrate`) and reuses the image for `api`/`worker`. On a fresh database it migrates, seeds
the 10 sample documents through the worker queue (all reach `ready`, the price list
restricted to `sales`) and serves the UI and API from port 8000.

### Public demo settings

| Variable | Demo value | Why |
|---|---|---|
| `ENVIRONMENT` | `production` | enables the startup guards (strong `JWT_SECRET`, no memory backend, no offline chat model) |
| `JWT_SECRET` | 48+ random chars | signs demo tokens |
| `DEMO_AUTH_ENABLED` | `true` | persona sign-in (ADR 0010); never for real tenants |
| `DEMO_SEED_CORPUS` | `true` | idempotent sample-corpus ingestion at startup |
| `UPLOADS_ENABLED` | your call | `false` keeps the demo to the sample corpus |
| `RATE_LIMIT_PER_MINUTE` | low, e.g. `10` | protects LLM spend per user |
| `OPENAI_API_KEY`, `CHAT_PROVIDER=openai`, `EMBEDDING_PROVIDER=openai` | key required | production refuses the offline chat model; real embeddings are what make semantic search worth showing. Also set a monthly spend limit in the OpenAI dashboard |
| `SIMILARITY_THRESHOLD` | calibrate | 0.25 is a starting point for `text-embedding-3-small` (docs/EVALUATION.md) |

## Production reference on AWS

```mermaid
flowchart LR
    alb[ALB + WAF] --> api[ECS Fargate: api]
    api --> rds[(RDS PostgreSQL 16/17<br/>pgvector extension)]
    worker[ECS Fargate: worker xN] --> rds
    api --> ec[(ElastiCache Redis)]
    api --> s3[(S3: documents<br/>SSE-KMS)]
    worker --> s3
    api --> openai[OpenAI / Azure OpenAI / Bedrock]
    worker --> openai
    sm[Secrets Manager] -. env .-> api & worker
    api -. /metrics .-> amp[Managed Prometheus + Grafana]
```

Checklist:
- **Secrets**: `JWT_SECRET` (or switch to RS256/JWKS), `OPENAI_API_KEY`, DB credentials from
  Secrets Manager / SSM, injected as env vars; never in images or the repo.
- **Identity**: tokens issued by the corporate IdP; set `JWT_ISSUER`/`JWT_AUDIENCE` to match.
- **Database**: RDS with pgvector; `migrate` runs as a one-off ECS task before deploying.
  Tune `hnsw.ef_search` (`HNSW_EF_SEARCH`) for the recall/latency target; raise
  `maintenance_work_mem` for index builds.
- **Blob storage**: implement the `FileStorage` port with S3 (a ~40-line adapter); the local
  adapter is for single-host use.
- **Scaling**: API is stateless (scale on CPU/latency); workers scale on queue depth
  (`SELECT count(*) FROM documents WHERE status='pending'`).
- **Network**: `/metrics` only reachable from the monitoring network; TLS at the ALB.
- **Guards**: `ENVIRONMENT=production` refuses to start with the dev JWT secret, the offline
  generator or the in-memory backend.
