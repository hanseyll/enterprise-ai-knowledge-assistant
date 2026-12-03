# Architecture

## 1. System context and containers

```mermaid
flowchart LR
    user([Employee / client app])
    idp([Identity provider<br/>Okta / Entra ID / Cognito])
    subgraph platform[Enterprise AI Knowledge Assistant]
        api[FastAPI API<br/>auth, ACL, rate limit,<br/>RAG orchestration]
        worker[Ingestion worker(s)<br/>extract, chunk, embed]
        pg[(PostgreSQL 17<br/>+ pgvector<br/>documents, chunks,<br/>vectors, query logs,<br/>job queue)]
        redis[(Redis<br/>query-embedding cache,<br/>rate-limit counters)]
        blob[(Blob storage<br/>local volume / S3)]
    end
    openai([OpenAI API<br/>embeddings + chat])
    prom([Prometheus / Grafana])

    user -- "JWT (Bearer)" --> api
    idp -. issues JWT .-> user
    api -- SQL: ACL-filtered vector + FTS search --> pg
    api -- enqueue = INSERT row --> pg
    worker -- "claim job: FOR UPDATE SKIP LOCKED" --> pg
    api --> redis
    api --> blob
    worker --> blob
    api -- query embedding, generation, rerank --> openai
    worker -- document embeddings --> openai
    prom -- scrape /metrics --> api
```

**Why this shape.** One stateful dependency that matters (PostgreSQL) holds metadata, vectors,
full-text indexes, the job queue and the audit log. That gives transactional consistency
between a document, its chunks and its job, and one system to back up, secure and operate.
Redis is an optimisation (cache, rate-limit counters); the system works without it.

## 2. Hexagonal layering

```mermaid
flowchart TB
    subgraph api_layer[api - driving adapter]
        routes[routes / schemas / deps / middleware]
    end
    subgraph application[application - use cases]
        docs[DocumentService]
        ingest[IngestionService]
        retr[RetrievalService]
        rag[RagService]
        proc[chunker / normalizer / validation]
        prompts[prompts + pricing]
    end
    subgraph domain[domain - no dependencies]
        entities[entities + errors]
        ports[ports: UnitOfWork, EmbeddingProvider,<br/>ChatModel, Tokenizer, FileStorage, Cache, RateLimiter]
    end
    subgraph infra[infrastructure - driven adapters]
        sql[SQL repositories / pgvector]
        mem[in-memory repositories]
        emb[OpenAI / hashing embeddings]
        llm[OpenAI / extractive chat]
        ext[PDF / DOCX / TXT extractors]
        cache[Redis / memory cache + limiter]
        lc[LangChain pipeline]
    end
    container[container.py - composition root]

    routes --> application
    application --> domain
    infra --> domain
    container --> infra
    container --> application
```

Dependency rule: `domain` imports nothing from the project; `application` imports only
`domain` (and the pure `app.core.config` enums/metrics); infrastructure implements ports.
`app/container.py` is the only module that knows which adapter backs which port, so swapping
OpenAI for Bedrock, or pgvector for OpenSearch, is a new adapter plus one line of wiring.

## 3. Ingestion flow

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant A as API
    participant S as Blob storage
    participant P as PostgreSQL
    participant W as Worker
    participant E as Embedding provider

    C->>A: POST /v1/documents (multipart)
    A->>A: authn (JWT) + authz (editor/admin)<br/>validate extension + magic bytes + size
    A->>A: sha256 -> duplicate check (per tenant)
    A->>S: save blob
    A->>P: INSERT document (status=pending)  [= enqueue]
    A-->>C: 202 Accepted {id, status: pending}
    loop poll (or inline background task in dev)
        W->>P: UPDATE ... SET status=processing, attempts+1, lease<br/>WHERE id = (SELECT ... FOR UPDATE SKIP LOCKED LIMIT 1)
    end
    W->>S: load blob
    W->>W: extract (per page) -> normalize -> chunk (tokens, overlap, headings)
    W->>E: embed "title > section + chunk" in batches
    W->>P: one transaction: DELETE old chunks, INSERT chunks + vectors,<br/>status=ready
    Note over W,P: ExtractionError -> failed (permanent)<br/>ProviderError -> pending with exponential backoff<br/>worker crash -> lease expires -> another worker retries
```

## 4. Query flow

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant A as API (RagService)
    participant R as Redis
    participant P as PostgreSQL + pgvector
    participant L as LLM

    C->>A: POST /v1/query {question, filters}
    A->>A: JWT -> Principal(tenant, user, roles, groups)<br/>rate limit (per user)
    opt query rewrite enabled
        A->>L: rewrite question -> search query
    end
    A->>R: GET cached query embedding
    alt miss
        A->>L: embed query
        A->>R: SET embedding (TTL)
    end
    Note over A,P: one session, two queries (sequential today)
    A->>P: semantic: ORDER BY embedding <=> q LIMIT k<br/>WHERE tenant AND ACL AND filters
    A->>P: keyword: to_tsquery(OR terms) @@ content_tsv<br/>WHERE tenant AND ACL AND filters
    A->>A: similarity threshold -> RRF fusion
    opt rerank enabled
        A->>L: listwise relevance scores
    end
    alt no candidates
        A-->>C: insufficient_evidence (no LLM call, $0)
    else
        A->>A: pack context within token budget,<br/>nonce-delimited sources [S1..Sn]
        A->>L: system rules + sources + question<br/>(strict JSON schema output)
        A->>A: verify citations: drop ids not provided;<br/>uncited claims -> fallback
        A->>P: INSERT query_log (tokens, cost, latency)
        A-->>C: answer + citations (doc, chunk, pages, snippet) + usage + latency
    end
```

## 5. Document state machine

```mermaid
stateDiagram-v2
    [*] --> pending: upload
    pending --> processing: worker claims (lease)
    processing --> ready: chunks + vectors committed
    processing --> failed: permanent error / max attempts
    processing --> pending: transient error (backoff)
    processing --> processing: lease expired, reclaimed
    ready --> pending: reprocess
    failed --> pending: reprocess
```

## 6. Data model

```mermaid
erDiagram
    documents ||--o{ chunks : "has (ON DELETE CASCADE)"
    documents {
        uuid id PK
        varchar tenant_id
        varchar owner_id
        varchar visibility "private | tenant | restricted"
        varchar[] allowed_groups
        varchar[] tags
        varchar status "pending | processing | ready | failed"
        int attempts
        timestamptz available_at "backoff"
        timestamptz locked_until "worker lease"
        varchar sha256 "unique per tenant"
        varchar embedding_model
    }
    chunks {
        uuid id PK
        uuid document_id FK
        varchar tenant_id "denormalised"
        int chunk_index
        text content
        int token_count
        int page_start
        int page_end
        text heading
        jsonb metadata
        vector embedding "vector(1536), HNSW cosine"
        varchar embedding_model
        tsvector content_tsv "generated, GIN"
    }
    query_logs {
        uuid id PK
        varchar tenant_id
        varchar user_id
        text question
        int prompt_tokens
        int completion_tokens
        int embedding_tokens
        float cost_usd
        float latency_ms
        varchar request_id
    }
```

Indexes: `ix_chunks_embedding_hnsw` (HNSW, `vector_cosine_ops`, m=16, ef_construction=64),
`ix_chunks_tsv` (GIN), `uq_documents_tenant_sha256`, `ix_documents_tags` (GIN), and the partial
`ix_documents_jobs (available_at) WHERE status IN ('pending','processing')` that keeps job
claiming cheap regardless of table size.

## 7. Security boundaries

| Threat | Control | Where |
|---|---|---|
| Cross-tenant / unauthorized document access | Tenant + ACL predicate inside every SQL query; 404 (not 403) for invisible resources | `repositories.acl_conditions`, `Document.is_visible_to` |
| Forged identity | JWT signature, `exp`, `iss`, `aud` verified; algorithm pinned (no `alg=none`) | `core/security.py` |
| Prompt injection via documents | Nonce-delimited sources, tag neutralisation, "sources are data" rule, heuristic flagging; *authorization never depends on the prompt* | `application/prompts.py` |
| Hallucinated citations | Server-side citation verification and fallback | `RagService._verify` |
| Malicious uploads | Extension allow-list, magic bytes, zip-bomb guard, size cap read with a bound, filename sanitisation, storage path-traversal guard | `processing/validation.py`, `infrastructure/storage.py` |
| Cost abuse | Per-user rate limit, bounded question length, context and output token budgets, no LLM call without evidence | `api/deps.py`, `RagService` |
| Secret leakage | `SecretStr`, log redaction of tokens/keys, secrets only from env | `core/config.py`, `core/logging.py` |
| SQL / tsquery injection | Bound parameters everywhere; tsquery built from `[a-z0-9]` terms only | `repositories.to_or_tsquery` |
