# ADR 0004: Hybrid retrieval with Reciprocal Rank Fusion

**Status:** Accepted

## Context
Dense retrieval handles paraphrase but misses exact tokens (policy numbers, error codes,
product names, acronyms); lexical retrieval is the opposite. Their scores (cosine in [-1,1]
vs `ts_rank`) are not on comparable scales, so weighted score sums need per-corpus calibration.

## Decision
- Semantic: pgvector top-`RETRIEVAL_CANDIDATE_K` (default 20) above `SIMILARITY_THRESHOLD`.
- Keyword: Postgres FTS over a generated `tsvector` (english config, heading + content),
  queried with an **OR** tsquery built from sanitised terms (recall-oriented; `ts_rank` with
  length normalisation orders by how many terms match). Not true BM25 (no IDF saturation).
- Fusion: **RRF**, `score = sum 1/(60 + rank)`; rank-based, no calibration needed.
- The similarity threshold applies to semantic candidates only: an exact lexical match is
  evidence even when the embedding is not close.
- Optional LLM listwise reranking of the fused candidates, and optional LLM query rewriting.
  Both degrade gracefully to the un-reranked/original query on provider errors.

## Consequences
+ Measured on the sample corpus (offline baseline): hybrid recall@5 0.95 vs 0.93 semantic and
  0.84 keyword; see docs/EVALUATION.md.
+ Single round-trip-cheap SQL queries; no extra search engine.
- Two queries per search (sequential in one session today; could be one SQL with CTEs).
- The threshold is embedding-model specific and must be tuned per model (documented).
