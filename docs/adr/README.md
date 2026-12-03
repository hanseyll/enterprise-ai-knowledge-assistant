# Architecture Decision Records

Format: context, decision, consequences (Michael Nygard). Status values: Accepted, Superseded.

| # | Decision | Status |
|---|---|---|
| [0001](0001-hexagonal-architecture.md) | Hexagonal architecture with a single composition root | Accepted |
| [0002](0002-pgvector-and-embedding-dimensions.md) | PostgreSQL + pgvector (HNSW, cosine) as the vector store; dimension as a schema contract | Accepted |
| [0003](0003-postgres-job-queue.md) | Ingestion queue in PostgreSQL (`FOR UPDATE SKIP LOCKED` + leases) instead of a broker | Accepted |
| [0004](0004-hybrid-search-rrf.md) | Hybrid retrieval: pgvector + Postgres full-text fused with Reciprocal Rank Fusion | Accepted |
| [0005](0005-authn-authz.md) | JWT verification + document-level ACL enforced in SQL | Accepted |
| [0006](0006-grounding-and-citations.md) | Structured outputs + server-side citation verification + no-evidence short-circuit | Accepted |
| [0007](0007-offline-providers.md) | Deterministic offline providers for tests, CI and keyless demos | Accepted |
| [0008](0008-caching-strategy.md) | Cache query embeddings only; no answer cache | Accepted |
| [0009](0009-langchain-scope.md) | LangChain for orchestration only, behind our retrieval and security boundary | Accepted |
| [0010](0010-web-ui-and-demo-personas.md) | Web UI served by the API; demo sign-in with server-defined personas | Accepted |
