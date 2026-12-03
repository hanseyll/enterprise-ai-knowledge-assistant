# Evaluation report - 2026-12-03T00:43:01Z

- dataset: `acme_eval_v1.jsonl` (32 questions)
- backend: `postgres`; embeddings: `hashing-v1-1536`; chat: `extractive-offline-v1`
- chunking: 400 tokens / 60 overlap; k=5; similarity threshold=0.0

## Retrieval

| mode | precision@5 | recall@5 | mrr | hit@5 | ndcg@5 | latency_p50_ms | latency_p95_ms |
|---|---|---|---|---|---|---|---|
| semantic | 0.2828 | 0.931 | 0.8736 | 0.931 | 0.6219 | 4.51 | 5.12 |
| keyword | 0.3379 | 1.0 | 0.9598 | 1.0 | 0.7289 | 3.52 | 4.1 |
| hybrid | 0.3448 | 1.0 | 0.9379 | 1.0 | 0.723 | 5.67 | 6.28 |
| hybrid+rerank | 0.331 | 0.9655 | 0.9655 | 0.9655 | 0.7265 | 6.49 | 6.98 |

## Generation

| metric | value |
|---|---|
| answer_rate_answerable | 0.7931 |
| abstention_rate_unanswerable | 1.0 |
| citation_precision | 0.9638 |
| faithfulness | n/a |
| answer_relevancy | n/a |
| latency_p50_ms | 6.98 |
| latency_p95_ms | 7.73 |
| mean_prompt_tokens | 3639.3 |
| mean_completion_tokens | 353.7 |
| mean_embedding_tokens | 1.0 |
| mean_cost_usd_per_query | 0.0 |
| total_cost_usd | 0.0 |
