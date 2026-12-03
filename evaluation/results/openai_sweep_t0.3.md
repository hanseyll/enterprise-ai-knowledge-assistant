# Evaluation report - 2026-12-03T05:00:18Z

- dataset: `acme_eval_v1.jsonl` (32 questions)
- backend: `postgres`; embeddings: `text-embedding-3-small`; chat: `gpt-4.1-mini`
- chunking: 400 tokens / 60 overlap; k=5; similarity threshold=0.3

## Retrieval

| mode | precision@5 | recall@5 | mrr | hit@5 | ndcg@5 | latency_p50_ms | latency_p95_ms |
|---|---|---|---|---|---|---|---|
| semantic | 0.4069 | 1.0 | 0.9655 | 1.0 | 0.8352 | 363.86 | 416.42 |
| hybrid | 0.4069 | 1.0 | 1.0 | 1.0 | 0.8529 | 92.05 | 98.68 |

## Generation

| metric | value |
|---|---|
| answer_rate_answerable | 1.0 |
| abstention_rate_unanswerable | 1.0 |
| citation_precision | 1.0 |
| faithfulness | n/a |
| answer_relevancy | n/a |
| latency_p50_ms | 1277.34 |
| latency_p95_ms | 1831.93 |
| mean_prompt_tokens | 1083.0 |
| mean_completion_tokens | 43.7 |
| mean_embedding_tokens | 1.0 |
| mean_cost_usd_per_query | 0.000503 |
| total_cost_usd | 0.016098 |
