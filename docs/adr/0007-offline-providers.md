# ADR 0007: Deterministic offline providers

**Status:** Accepted

## Context
Tests must be deterministic and free; CI has no API key; reviewers should be able to run the
system without an OpenAI account. Mocks scattered across tests drift from reality.

## Decision
Ship two clearly-labelled offline adapters behind the same ports:
- `HashingEmbeddingProvider` (`hashing-v1-<dims>`): signed feature hashing of unigrams and
  bigrams, L2-normalised. Captures lexical overlap only.
- `ExtractiveChatModel` (`extractive-offline-v1`): **not an LLM**. It parses the real prompt
  produced by the application layer and returns the highest-overlap source sentences with
  `[S#]` citations, or `insufficient_evidence`.
Plus `DATABASE_BACKEND=memory` for a database-less demo. OpenAI adapters are tested against
a mocked HTTP transport (request shape, batching, ordering, errors), not against the network.

Production settings reject `extractive` and `memory` (validated at startup).

## Consequences
+ Full pipeline (prompt format included) exercised in tests and the evaluation gate.
+ Offline evaluation numbers are real measurements of a *baseline*; they are reported as
  such and never presented as LLM quality.
- No automated test proves real OpenAI quality; that requires running the evaluation with a
  key (`--ragas`), which has not been done in this environment.
