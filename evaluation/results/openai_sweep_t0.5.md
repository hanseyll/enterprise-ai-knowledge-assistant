# Evaluation report - 2026-12-03T05:02:22Z

- dataset: `acme_eval_v1.jsonl` (32 questions)
- backend: `postgres`; embeddings: `text-embedding-3-small`; chat: `gpt-4.1-mini`
- chunking: 400 tokens / 60 overlap; k=5; similarity threshold=0.5

## Retrieval

| mode | precision@5 | recall@5 | mrr | hit@5 | ndcg@5 | latency_p50_ms | latency_p95_ms |
|---|---|---|---|---|---|---|---|
| semantic | 0.1241 | 0.5345 | 0.5517 | 0.5517 | 0.3139 | 361.06 | 416.29 |
| hybrid | 0.3379 | 1.0 | 0.9598 | 1.0 | 0.7289 | 92.13 | 95.89 |

## Generation

| metric | value |
|---|---|
| answer_rate_answerable | 1.0 |
| abstention_rate_unanswerable | 1.0 |
| citation_precision | 1.0 |
| faithfulness | n/a |
| answer_relevancy | n/a |
| latency_p50_ms | 1277.88 |
| latency_p95_ms | 2465.41 |
| mean_prompt_tokens | 1057.9 |
| mean_completion_tokens | 41.6 |
| mean_embedding_tokens | 1.0 |
| mean_cost_usd_per_query | 0.00049 |
| total_cost_usd | 0.01567 |
