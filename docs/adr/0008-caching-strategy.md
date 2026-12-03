# ADR 0008: Cache query embeddings only

**Status:** Accepted

## Context
Candidates: query embeddings, retrieval results, full answers (semantic cache).

## Decision
Cache only **query embeddings** in Redis (`emb:v1:{model}:{dims}:{sha256(text)}`, TTL 7 days,
float32 bytes). They are a pure function of (model, text): no staleness, no authorization
implications, and a hit saves a provider round trip (~100-300 ms) and its cost.
Cache failures are logged and fall through to the provider (cache is never a dependency).

Rejected for now:
- **Answer / semantic caching**: answers depend on the caller's ACL and on the corpus at
  that moment; a correct key would need tenant + ACL fingerprint + corpus version, and a
  semantic (similar-question) cache risks returning an answer to a subtly different question.
- **Retrieval-result caching**: invalidation on every upload/delete/ACL change.

## Consequences
+ Safe by construction; measurable win for repeated questions.
- Generation cost is not reduced by caching; OpenAI prompt caching (stable system-prompt
  prefix) helps there and needs no code.
