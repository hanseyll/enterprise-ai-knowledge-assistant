# ADR 0003: Ingestion queue in PostgreSQL instead of a message broker

**Status:** Accepted

## Context
Uploads must return quickly while extraction and embedding (seconds to minutes, rate
limited by the provider) run asynchronously, with retries, crash recovery and observability.
The classic setup (RabbitMQ/SQS + Celery) introduces a **dual write**: the API must commit the
document row *and* publish a message; if one succeeds and the other fails we get orphans or
lost jobs, which needs an outbox to fix.

## Decision
The `documents` table *is* the queue:
- enqueue = `INSERT ... status='pending'` in the same transaction as the metadata;
- claim = `UPDATE ... SET status='processing', attempts=attempts+1, locked_until=now()+lease
  WHERE id = (SELECT id ... FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *`;
- transient failure = back to `pending` with exponential backoff (`available_at`);
- permanent failure (unextractable file) = `failed` with the error;
- worker crash = lease expires and another worker reclaims the job; after `max_attempts`
  the reaper marks it `failed`;
- a partial index on `available_at WHERE status IN ('pending','processing')` keeps claims O(log n).

## Consequences
+ No dual write, no outbox, no extra infrastructure; job state is queryable with SQL and
  visible in the API (`status`, `attempts`, `error`).
+ Horizontal scaling: run N workers; SKIP LOCKED gives exclusive claims (integration-tested).
- Polling adds up to `WORKER_POLL_INTERVAL_SECONDS` latency (LISTEN/NOTIFY could remove it).
- Not suitable for very high-throughput event streams (>~1k jobs/s); a broker would be
  justified then, ideally fed by an outbox from this same table.
