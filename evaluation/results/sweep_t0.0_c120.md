# Evaluation report - 2026-12-03T00:20:28Z

- dataset: `acme_eval_v1.jsonl` (32 questions)
- backend: `memory`; embeddings: `hashing-v1-1536`; chat: `extractive-offline-v1`
- chunking: 120 tokens / 20 overlap; k=5; similarity threshold=0.0

## Retrieval

| mode | precision@5 | recall@5 | mrr | hit@5 | ndcg@5 | latency_p50_ms | latency_p95_ms |
|---|---|---|---|---|---|---|---|
| semantic | 0.3655 | 0.9138 | 0.8966 | 0.931 | 0.4945 | 4.94 | 5.28 |
| keyword | 0.2483 | 0.7241 | 0.5776 | 0.7241 | 0.33 | 4.53 | 5.32 |
| hybrid | 0.3655 | 0.9483 | 0.8218 | 0.9655 | 0.4804 | 9.48 | 10.18 |

## Generation

| metric | value |
|---|---|
| answer_rate_answerable | 0.7931 |
| abstention_rate_unanswerable | 1.0 |
| citation_precision | 0.9493 |
| faithfulness | n/a |
| answer_relevancy | n/a |
| latency_p50_ms | 9.84 |
| latency_p95_ms | 10.74 |
| mean_prompt_tokens | 739.9 |
| mean_completion_tokens | 54.9 |
| mean_embedding_tokens | 1.0 |
| mean_cost_usd_per_query | 0.0 |
| total_cost_usd | 0.0 |
