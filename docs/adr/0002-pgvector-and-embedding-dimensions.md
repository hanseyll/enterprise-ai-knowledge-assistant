# ADR 0002: PostgreSQL + pgvector as the vector store; embedding dimension as a schema contract

**Status:** Accepted

## Context
We need ANN search over chunk embeddings, combined with tenant/ACL/metadata filters and
full-text search, with transactional consistency between documents and chunks. Options:
dedicated vector DBs (Pinecone, Weaviate, Qdrant, Milvus), OpenSearch k-NN, or pgvector.

## Decision
- pgvector (`pgvector/pgvector:pg17`, pgvector >= 0.8) with an **HNSW** index on
  `vector_cosine_ops` (m=16, ef_construction=64), `hnsw.ef_search=80` per query.
- `SET LOCAL hnsw.iterative_scan = relaxed_order` so filtered queries keep scanning the
  index until `LIMIT` rows pass the ACL/metadata predicates (HNSW applies filters *after*
  the index scan; without this, selective filters return fewer than k rows). Rows are
  re-sorted by similarity in the adapter because relaxed order can be slightly out of order.
- Cosine distance; OpenAI embeddings are unit-normalised, so cosine = dot product ranking.
- Embedding dimension (default 1536, `text-embedding-3-small`) is fixed in the migration and
  verified at startup against the provider (`_check_vector_dimensions`): a mismatch fails
  fast instead of failing on the first insert.
- Every chunk stores `embedding_model`; searches filter on the active model, so vectors from
  different embedding spaces are never compared.

## Model replacement procedure
Same dimension: searches filter on the *active* model, so chunks embedded with the old model
become invisible the moment the setting changes. Either re-embed everything (reprocess) with
the new model *before* switching reads, or accept a degraded window. Zero-downtime migration
would need a backfill that writes new-model chunks next to the old ones (today
`replace_for_document` replaces all chunks of a document); this is on the roadmap. Each document's chunks are replaced atomically. Different dimension: add a new column/table and migration, backfill,
switch reads, drop the old column (expand/contract).

## Consequences
+ One database for metadata, vectors, FTS, queue and audit; ACID across them; SQL filters.
+ HNSW gives good recall/latency up to tens of millions of vectors on a single node.
- Vertical scaling; past ~50-100M vectors or very high QPS, a dedicated engine (or
  partitioning by tenant) becomes attractive. The `ChunkRepository` port keeps that move local.
- HNSW build is memory-hungry; bulk loads should raise `maintenance_work_mem`.
