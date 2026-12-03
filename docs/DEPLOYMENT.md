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
| `OPENAI_API_KEY`, `CHAT_PROVIDER=openai`, `EMBEDDING_PROVIDER=openai` | key required | production refuses the offline chat model; real embeddings are what make semantic search worth showing |
| `SIMILARITY_THRESHOLD` | calibrate | 0.25 is a starting point for `text-embedding-3-small` (docs/EVALUATION.md) |

### Protections when the public can upload

A public demo that accepts uploads has two risks: one visitor's file reaching another
visitor's answers, and strangers spending the OpenAI budget. Every limit below is off by
default (`0`), so non-demo deployments are unaffected.

| Variable | `render.yaml` | Effect |
|---|---|---|
| `UPLOADS_FORCE_PRIVATE` | `true` | every upload is stored as `private`, whatever the form says |
| (always on with demo sign-in) | | every `POST /v1/demo/token` mints a **new identity** (`alice-3f9c1a2e`) with the persona's roles and groups, so "private" means private to that visitor, not to everyone who picks Alice. The UI keeps one token per persona per tab, so switching back returns to your own uploads |
| `UPLOAD_RETENTION_HOURS` | `24` | a background task (every `UPLOAD_CLEANUP_INTERVAL_SECONDS`, 600) deletes older uploads: rows, chunks and stored files. The sample corpus is kept. It purges **all tenants**, so it is for demos only |
| `MAX_UPLOAD_MB` | `2` | larger files get 413 (rejected uploads do not count against the quotas) |
| `UPLOADS_PER_USER_PER_DAY` | `5` | per identity; 429 with a clear message |
| `DAILY_UPLOAD_CAP` | `100` | deployment-wide, resets at 00:00 UTC |
| `DAILY_QUERY_CAP` | `1000` | deployment-wide ceiling on `/v1/query` + `/v1/search` |
| `RATE_LIMIT_PER_MINUTE` | `10` | per identity, all write/LLM endpoints |
| `DEMO_TOKENS_PER_IP_PER_HOUR` | `30` | per client address, needs `--proxy-headers` + `FORWARDED_ALLOW_IPS` behind a proxy |

Limits of these limits, stated plainly:
- A visitor can sign in again to get a fresh identity, so per-identity limits slow people
  down but do not stop a determined one. The **global daily caps** are the real ceiling,
  and the **monthly budget limit in the OpenAI dashboard** is the hard stop. Set it.
- The per-IP limit trusts `X-Forwarded-For`, which a client can pre-fill; it is a speed bump.
- Without `REDIS_URL` the counters live in process memory: a restart (deploy, or Render's
  free tier waking from sleep) resets them. Add a Redis/Key Value instance to make them
  survive restarts.
- Uploaded files are not scanned for malware; they are parsed as text (PDF/DOCX/TXT/MD only,
  extension allow-list plus magic-byte check) and never served back as files.

## Public demo on Render + Neon

The cheapest working setup: Render runs the Docker image (API + UI + inline ingestion, one
service), Neon hosts PostgreSQL with pgvector. Both have free tiers. `render.yaml` describes
the service; only the two secrets are typed in by you.

1. **Neon**: create a project (region *AWS US East 1 (N. Virginia)*, next to Render's
   `virginia`). In *Connect*, turn **off** "Connection pooling" and copy the connection string
   (`postgresql://…@ep-….neon.tech/neondb?sslmode=require&channel_binding=require`). Use the
   direct host, not `-pooler`: asyncpg's prepared statements do not work through PgBouncer in
   transaction mode. The URL can be pasted as is; the app adds the asyncpg driver and
   translates `sslmode`. pgvector needs no setup: the first migration runs
   `CREATE EXTENSION IF NOT EXISTS vector`.
2. **OpenAI**: create a key for this project only and set a **monthly budget** on the
   project (Settings → Limits).
3. **Render**: *New → Blueprint*, pick this GitHub repository. Render reads `render.yaml` and
   asks for `DATABASE_URL` and `OPENAI_API_KEY` (paste them there, never in the repo or a
   chat). `JWT_SECRET` is generated by Render.
4. The first deploy builds the image (~3 min), runs `alembic upgrade head` against Neon,
   starts the API and ingests the 10 sample documents (a few cents of embeddings at most,
   once: later starts find them by SHA-256). Open the `onrender.com` URL and sign in as a persona.
5. Check: `GET /health/ready` reports the database; in the UI, Carol gets the Business plan
   price and Bob does not.

If the sample documents show `failed` (wrong key, no credit on the OpenAI account), fix
the cause and restart the service from the Render dashboard: seeding re-queues failed
sample documents. With `INGESTION_MODE=inline` the API itself retries transient provider
errors (backoff 5 s, 10 s, then failed), so no worker service is needed.

Free-tier behaviour to expect: the Render service sleeps after 15 minutes without traffic
and takes about a minute to wake; Neon suspends compute when idle and resumes on the first
connection. The Render disk is ephemeral: uploaded *files* vanish on restart, but their
chunks are in Postgres, so answers still work; only *Reprocess* of such a document fails,
and retention deletes it within 24 h anyway.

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
