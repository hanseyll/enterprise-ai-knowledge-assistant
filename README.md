# Enterprise AI Knowledge Assistant

**Retrieval-Augmented Generation over an organization's documents, with document-level access
control and answers whose citations are checked on the server.**

**Live demo:** https://knowledge-assistant-szop.onrender.com. Sign in as a persona and ask
"How much does the Business plan cost?" as Carol (sales), then as Bob (finance). Free tier:
the first request after 15 idle minutes takes about a minute while the service wakes up.

Upload PDFs, Word documents and text files; ask questions in natural language; get answers
grounded in the documents you're allowed to read, with every claim linked to the exact
document, section and page it came from. When the documents don't contain the answer, the
assistant says so instead of guessing.

[![CI](https://img.shields.io/badge/CI-GitHub_Actions-blue)](.github/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.12%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

> Portfolio project. The RAG pipeline is built **from first principles**: provider APIs and
> SQL, no framework. A LangChain version of the same flow sits next to it for comparison.

---

## Problem statement

Company knowledge is spread across policies, runbooks and handbooks. Keyword search misses
paraphrases, and generic chatbots make things up and ignore permissions. An enterprise
assistant has to:

1. find the right passages even when the question uses different words;
2. never show a user content they are not authorised to see, **whatever the prompt says**;
3. answer only from those passages, cite them verifiably, and abstain when evidence is missing;
4. be observable, cost-accountable and safe to operate.

## Features

| Area | What is implemented |
|---|---|
| Documents | Upload PDF / DOCX / TXT / Markdown (magic-byte validation, size limits, zip-bomb guard), per-tenant dedup (SHA-256), status tracking, delete, reprocess |
| Ingestion | Async pipeline with a PostgreSQL job queue (`FOR UPDATE SKIP LOCKED`, leases, exponential backoff, permanent vs transient failures); page-preserving extraction; normalization; token-aware chunking with overlap and section boundaries; contextual chunk headers |
| Embeddings | OpenAI `text-embedding-3-*` (batched, dimension contract checked at startup), Redis query-embedding cache, deterministic offline embedder |
| Retrieval | pgvector HNSW (cosine) with iterative filtered scans, Postgres full-text search, **hybrid Reciprocal Rank Fusion**, metadata filters (documents, tags, types), similarity thresholds, optional LLM reranking and query rewriting |
| Generation | Versioned prompts, nonce-delimited sources, strict JSON-schema structured outputs, **server-side citation verification**, insufficient-evidence fallback (no LLM call without evidence) |
| Security | JWT (signature/exp/iss/aud, algorithm pinned), roles (viewer/editor/admin), **document ACL enforced inside SQL** (private / tenant / group-restricted), cross-tenant isolation (404), per-user rate limiting, prompt-injection hardening + detection, secret redaction in logs |
| Observability | Structured JSON logs with request IDs, Prometheus metrics (HTTP, per-stage RAG latency, tokens by stage, cost, ingestion), readiness checks |
| Cost | Token usage from provider responses, configurable price table, cost per request in every response, `/v1/usage` per user/tenant from a query audit log |
| Evaluation | Labelled dataset, Precision/Recall/MRR/nDCG@k per search mode, abstention and citation precision, latency and tokens, Ragas faithfulness/relevancy, CI quality gate |
| Framework comparison | Same flow in LangChain LCEL over the same ACL-enforcing retriever |
| Web UI | React + TypeScript: chat with clickable citations, persona switcher to see ACL in action, document upload with live status, search-strategy comparison, usage and cost |

## Architecture

```mermaid
flowchart LR
    user([Client]) -- JWT --> api[FastAPI API]
    api -- "ACL-filtered vector + full-text SQL" --> pg[(PostgreSQL + pgvector)]
    api -- "enqueue = INSERT" --> pg
    worker[Ingestion workers] -- "claim: SKIP LOCKED" --> pg
    api --> redis[(Redis: cache, rate limits)]
    api & worker --> blob[(Blob storage)]
    api & worker --> llm([OpenAI: embeddings + chat])
```

```mermaid
flowchart LR
    q[Question] --> e[Embed query<br/>cached] --> s[Semantic top-k<br/>pgvector HNSW]
    q --> k[Keyword top-k<br/>Postgres FTS]
    s & k --> f[RRF fusion<br/>+ threshold] --> r[Optional rerank] --> c[Context packing<br/>token budget]
    c --> g[LLM, strict JSON schema] --> v[Verify citations<br/>abstain if ungrounded] --> a[Answer + citations<br/>+ usage + latency]
```

Hexagonal layout: `domain` (entities, ports) ← `application` (use cases) ← `infrastructure`
(adapters), wired in a single composition root (`app/container.py`). Full diagrams
(sequence, state machine, ERD, security boundaries) are in
[docs/architecture/ARCHITECTURE.md](docs/architecture/ARCHITECTURE.md). Decisions and their
trade-offs are in the [ADRs](docs/adr/README.md).

```
app/
  domain/            entities, errors, ports (Protocols)
  application/       documents, ingestion, retrieval, rag, prompts, pricing, processing/
  infrastructure/    database/ (SQLAlchemy + pgvector), embeddings/, llm/, document_processing/,
                     cache, storage, memory (in-memory backend), langchain_rag/
  api/               routes, schemas, deps (auth, rate limit), middleware (tracing, errors)
  evaluation/        metrics + runner
  workers/           ingestion worker
  demo.py            demo personas + sample-corpus seed
frontend/            React + TypeScript + Vite web UI (served by the API in production)
alembic/             migrations
tests/               unit/, api/, integration/ (pgvector), evaluation/ (quality gate)
evaluation/          datasets/ + committed results/
docs/                architecture/, adr/, API, EVALUATION, LEARNING_NOTES, PROGRESS, ...
```

## Tech stack

Python 3.12+, FastAPI, Pydantic v2, React 19 + TypeScript + Vite (web UI), SQLAlchemy 2 (async) + asyncpg, Alembic, PostgreSQL 17 +
pgvector 0.8, Redis, OpenAI API (embeddings + chat, structured outputs), tiktoken, pypdf,
python-docx, structlog, Prometheus client, PyJWT, LangChain (comparison), Ragas (evaluation),
pytest + HTTPX, Ruff, mypy (strict), Docker, Docker Compose, GitHub Actions.

## Quick start

### Option A: no Docker, no API key (in-memory backend, offline providers)

```powershell
python -m venv .venv; .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
Copy-Item .env.example .env
# in .env set:  DATABASE_BACKEND=memory  SIMILARITY_THRESHOLD=0.0
#               DEMO_AUTH_ENABLED=true  DEMO_SEED_CORPUS=true
cd frontend; npm ci; npm run build; cd ..   # optional: the web UI (Node 20+)
uvicorn app.main:app --port 8000
```

Open http://localhost:8000 for the web UI (pick a persona) or http://localhost:8000/docs
for the API. `python scripts/demo.py` runs the same scenario from the command line. The offline providers are deterministic stand-ins (a lexical
hashing embedder and an *extractive* generator that is not an LLM), good for exploring the
API and running tests, not for judging answer quality.

### Option B: full stack with Docker Compose

```powershell
Copy-Item .env.example .env
# for real models set: OPENAI_API_KEY=..., EMBEDDING_PROVIDER=openai, CHAT_PROVIDER=openai
docker compose up -d --build     # postgres+pgvector, redis, migrations, api + web UI, worker
python scripts/demo.py
```

The image builds the web UI too, so http://localhost:8000 serves it. To get the persona
sign-in, set `DEMO_AUTH_ENABLED=true` and `DEMO_SEED_CORPUS=true` in `.env`.

### Get a token

```powershell
python scripts/create_token.py --user alice --tenant acme --roles editor
python scripts/create_token.py --user bob --tenant acme --roles viewer --groups finance
```

> Real environment variables override `.env`. If your machine already defines
> `DATABASE_URL` or `JWT_SECRET` for another project, they will be used; unset them or
> override them for this shell.

## Web UI

![Same question, two personas](docs/screenshots/ui-acl-same-question.jpg)

The same question asked by Carol (sales) and then by Bob (finance): Carol gets the price
with a citation; for Bob the restricted price list never reaches the model, so the
assistant abstains. Other screens: documents (upload with live ingestion status, access
badges, chunk inspector), a search lab comparing semantic / keyword / hybrid results side
by side, and usage and cost per day.

Development with hot reload (API on :8000, UI on :5173 proxying `/v1` to the API):

```powershell
uvicorn app.main:app --port 8000 --reload
cd frontend; npm run dev
```

In production FastAPI serves `frontend/dist` itself: one container, one URL, no CORS
([ADR 0010](docs/adr/0010-web-ui-and-demo-personas.md)). Demo sign-in
(`DEMO_AUTH_ENABLED`) issues short-lived tokens for three fixed personas. It is meant for
a public demo; real tenants use an identity provider.

## Example use cases

```powershell
$H = @{ Authorization = "Bearer $(python scripts/create_token.py --roles editor)" }

# Upload a document visible only to the finance group
curl.exe -s -X POST localhost:8000/v1/documents -H "Authorization: $($H.Authorization)" `
  -F "file=@data/sample_corpus/expense_policy.md" -F "visibility=restricted" -F "allowed_groups=finance"

# Ask a question
curl.exe -s -X POST localhost:8000/v1/query -H "Authorization: $($H.Authorization)" `
  -H "Content-Type: application/json" -d '{\"question\": \"Who approves a 2,500 USD expense?\"}'
```

- HR: "How many vacation days can I carry over?" Answer cites the handbook section.
- Security: "What do I do if my laptop is stolen?" Answer cites the security policy.
- Sales (restricted): pricing is only retrievable by members of the `sales` group; anyone
  else gets "insufficient evidence", because the chunks never reach the model.
- Out-of-scope: "What's the pet policy?" The assistant abstains, and no LLM call is made
  when nothing relevant is retrieved.

More: [examples/requests.http](examples/requests.http).

## API endpoints

| Method | Path | Purpose |
|---|---|---|
| POST | `/v1/documents` | Upload (202, async ingestion) |
| GET | `/v1/documents` | List visible documents |
| GET | `/v1/documents/{id}` | Status and metadata |
| GET | `/v1/documents/{id}/chunks` | Inspect chunks |
| DELETE | `/v1/documents/{id}` | Delete |
| POST | `/v1/documents/{id}/reprocess` | Re-ingest |
| POST | `/v1/search` | Retrieval only, with scores |
| POST | `/v1/query` | Grounded answer + citations + usage |
| GET | `/v1/usage` | Tokens and cost per day/model |
| GET | `/health/live`, `/health/ready`, `/metrics` | Operations |

Details, payloads and error codes: [docs/API.md](docs/API.md).

## Testing

```powershell
pip install -e ".[dev,langchain]"
pytest                    # unit, API, security, evaluation gate; integration auto-skips without DB
ruff check .; ruff format --check .; mypy

# PostgreSQL + pgvector integration tests
docker compose up -d postgres
$env:TEST_DATABASE_URL="postgresql+asyncpg://rag:rag@localhost:5433/rag_test"; pytest tests/integration

# Web UI: Vitest + Testing Library (API mocked at fetch), strict type-check, build
cd frontend; npm ci; npm test; npm run build
```

The test suite uses deterministic adapters and a mocked OpenAI HTTP transport. No test calls
a paid API. Web UI: **19 tests** (citation rendering, API client errors and 401
handling, persona sign-in and switching, upload policy). Last local backend run: **160 passed** with `TEST_DATABASE_URL` set (Docker Compose
Postgres 17 + pgvector 0.8.7). Without a database the 9 integration tests skip. See
[docs/PROGRESS.md](docs/PROGRESS.md).

## Evaluation approach

32 labelled questions (factual, paraphrase, multi-document, unanswerable) over a fictional
10-document corpus. The harness measures retrieval (Precision/Recall/MRR/Hit/nDCG@k per
search mode), answers (abstention, citation precision, Ragas faithfulness and answer
relevancy), latency percentiles, tokens and cost.

Offline baseline (hashing embedder, extractive generator, measured):

| mode | recall@5 | MRR | nDCG@5 |
|---|---|---|---|
| semantic | 0.931 | 0.874 | 0.622 |
| keyword | 0.845 | 0.580 | 0.472 |
| **hybrid (RRF)** | **0.948** | 0.842 | 0.615 |

Abstention on unanswerable questions: 1.00. Citation precision: 0.96. The same run on
PostgreSQL + pgvector gives identical semantic numbers, but its full-text search alone
already reaches recall 1.00, because the in-memory keyword scorer has no stemming or
stopwords. On this small corpus hybrid doesn't beat a strong keyword baseline.

With real models (`text-embedding-3-small`, `gpt-4.1-mini`, PostgreSQL): recall@5 1.00 in
every mode, hybrid MRR 1.00, answer rate 1.00, abstention 1.00, citation precision 1.00,
Ragas faithfulness 1.00 and answer relevancy 0.88, at about $0.0005 per question without
rerank. The corpus is now too easy to separate the modes. Findings, the threshold
calibration and the exact commands are in [docs/EVALUATION.md](docs/EVALUATION.md).

## Screenshots

| Citation opens the source chunk | Swagger UI |
|---|---|
| ![Citation](docs/screenshots/ui-citation-drawer.jpg) | ![Swagger](docs/screenshots/swagger-overview.jpg) |

(Captured from a local run with the offline providers.)

## Documentation

- [Architecture](docs/architecture/ARCHITECTURE.md) and [ADRs](docs/adr/README.md)
- [API reference](docs/API.md)
- [Evaluation](docs/EVALUATION.md)
- [Custom pipeline vs LangChain](docs/FRAMEWORK_COMPARISON.md)
- [Deployment (Compose, public demo on Render + Neon, AWS reference)](docs/DEPLOYMENT.md)
- [Learning notes: AI engineering concepts in this codebase](docs/LEARNING_NOTES.md)
- [Progress, known limitations, technical debt](docs/PROGRESS.md)

## Known limitations

No OCR for scanned PDFs; PDF tables are extracted as plain text; English full-text
configuration; citation checks prove attribution, not entailment; the evaluation corpus
(10 documents, 32 questions) is too small to rank retrieval modes with real embeddings. Full list in [docs/PROGRESS.md](docs/PROGRESS.md).

## Roadmap

- Streaming answers (SSE) and conversational follow-ups with standalone-question rewriting
- S3 storage adapter, RS256/JWKS token verification, OpenTelemetry traces
- Cross-encoder reranking; true BM25 (ParadeDB); parent-child chunk retrieval
- Zero-downtime embedding-model migration; per-tenant partitioning at scale
- Online faithfulness sampling with an LLM judge; feedback capture in the API

## License

[MIT](LICENSE)
