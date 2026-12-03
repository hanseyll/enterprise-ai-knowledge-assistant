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

The image is multi-stage, runs as a non-root user, pre-downloads the tokenizer vocabulary
(no network needed at runtime) and has a `HEALTHCHECK` on `/health/live`.

> Status: the Dockerfile and Compose file are written but **have not been built or run in
> the original development environment**, because Docker Desktop failed to start there. CI
> builds the image (`docker` job). Treat the first `docker compose up` as unverified.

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
