# Evaluation report - 2026-12-03T04:58:09Z

- dataset: `acme_eval_v1.jsonl` (32 questions)
- backend: `postgres`; embeddings: `text-embedding-3-small`; chat: `gpt-4.1-mini`
- chunking: 400 tokens / 60 overlap; k=5; similarity threshold=0.0

## Retrieval

| mode | precision@5 | recall@5 | mrr | hit@5 | ndcg@5 | latency_p50_ms | latency_p95_ms |
|---|---|---|---|---|---|---|---|
| semantic | 0.4345 | 1.0 | 0.9655 | 1.0 | 0.8645 | 358.05 | 443.79 |
| hybrid | 0.3793 | 1.0 | 1.0 | 1.0 | 0.8005 | 92.08 | 92.59 |

## Generation

| metric | value |
|---|---|
| answer_rate_answerable | 1.0 |
| abstention_rate_unanswerable | 1.0 |
| citation_precision | 1.0 |
| faithfulness | n/a |
| answer_relevancy | n/a |
| latency_p50_ms | 1249.91 |
| latency_p95_ms | 1628.35 |
| mean_prompt_tokens | 1123.2 |
| mean_completion_tokens | 41.7 |
| mean_embedding_tokens | 1.0 |
| mean_cost_usd_per_query | 0.000516 |
| total_cost_usd | 0.016511 |
