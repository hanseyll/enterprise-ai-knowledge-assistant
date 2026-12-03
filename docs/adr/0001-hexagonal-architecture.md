# ADR 0001: Hexagonal architecture with a single composition root

**Status:** Accepted

## Context
The AI ecosystem changes monthly: embedding models, LLM vendors and vector databases are all
likely to be replaced during the system's lifetime. Business rules (authorization, grounding,
ingestion lifecycle) must not churn with them, and must be testable without network access.

## Decision
- `app/domain`: entities, errors and *ports* (`typing.Protocol`): `UnitOfWork`, repositories,
  `EmbeddingProvider`, `ChatModel`, `Tokenizer`, `FileStorage`, `Cache`, `RateLimiter`.
- `app/application`: use cases (`DocumentService`, `IngestionService`, `RetrievalService`,
  `RagService`) plus pure logic (chunking, prompts, pricing). Depends only on the domain.
- `app/infrastructure`: adapters (SQLAlchemy/pgvector, OpenAI, Redis, pypdf...).
- `app/container.py`: the only place that chooses adapters.
- Protocols instead of ABCs: adapters do not inherit from the domain; mypy checks
  conformance structurally.

Deliberately *not* done: CQRS, an event bus, a separate read model, a DI framework. The
problem does not need them yet.

## Consequences
+ Providers are swappable by configuration (`EMBEDDING_PROVIDER`, `CHAT_PROVIDER`,
  `DATABASE_BACKEND`); the whole application layer is tested with in-memory adapters in
  under 2 seconds.
+ The LangChain comparison could be added without touching use cases (ADR 0009).
- Some mapping code between ORM rows and domain dataclasses.
- Slight pragmatism: the application layer imports `app.core.config` enums and
  `app.core.metrics` counters directly rather than through ports.
