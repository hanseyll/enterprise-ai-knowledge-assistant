# Evaluation report - 2026-12-03T00:20:26Z

- dataset: `acme_eval_v1.jsonl` (32 questions)
- backend: `memory`; embeddings: `hashing-v1-1536`; chat: `extractive-offline-v1`
- chunking: 200 tokens / 30 overlap; k=5; similarity threshold=0.0

## Retrieval

| mode | precision@5 | recall@5 | mrr | hit@5 | ndcg@5 | latency_p50_ms | latency_p95_ms |
|---|---|---|---|---|---|---|---|
| semantic | 0.3379 | 0.9138 | 0.8966 | 0.931 | 0.5262 | 3.69 | 4.3 |
| keyword | 0.269 | 0.7931 | 0.5787 | 0.7931 | 0.3875 | 3.49 | 3.84 |
| hybrid | 0.3586 | 0.9828 | 0.8851 | 1.0 | 0.5461 | 7.11 | 7.66 |

## Generation

| metric | value |
|---|---|
| answer_rate_answerable | 0.7931 |
| abstention_rate_unanswerable | 1.0 |
| citation_precision | 0.9493 |
| faithfulness | n/a |
| answer_relevancy | n/a |
| latency_p50_ms | 7.5 |
| latency_p95_ms | 8.44 |
| mean_prompt_tokens | 862.7 |
| mean_completion_tokens | 54.9 |
| mean_embedding_tokens | 1.0 |
| mean_cost_usd_per_query | 0.0 |
| total_cost_usd | 0.0 |
