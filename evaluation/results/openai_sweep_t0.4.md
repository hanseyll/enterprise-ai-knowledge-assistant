# Evaluation report - 2026-12-03T05:01:18Z

- dataset: `acme_eval_v1.jsonl` (32 questions)
- backend: `postgres`; embeddings: `text-embedding-3-small`; chat: `gpt-4.1-mini`
- chunking: 400 tokens / 60 overlap; k=5; similarity threshold=0.4

## Retrieval

| mode | precision@5 | recall@5 | mrr | hit@5 | ndcg@5 | latency_p50_ms | latency_p95_ms |
|---|---|---|---|---|---|---|---|
| semantic | 0.2759 | 0.8276 | 0.8276 | 0.8276 | 0.6219 | 352.08 | 404.95 |
| hybrid | 0.3655 | 1.0 | 1.0 | 1.0 | 0.7906 | 92.06 | 92.73 |

## Generation

| metric | value |
|---|---|
| answer_rate_answerable | 1.0 |
| abstention_rate_unanswerable | 1.0 |
| citation_precision | 1.0 |
| faithfulness | n/a |
| answer_relevancy | n/a |
| latency_p50_ms | 1253.62 |
| latency_p95_ms | 1485.24 |
| mean_prompt_tokens | 1042.8 |
| mean_completion_tokens | 39.9 |
| mean_embedding_tokens | 1.0 |
| mean_cost_usd_per_query | 0.000481 |
| total_cost_usd | 0.015392 |
