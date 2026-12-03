# Evaluation report - 2026-12-03T00:20:23Z

- dataset: `acme_eval_v1.jsonl` (32 questions)
- backend: `memory`; embeddings: `hashing-v1-1536`; chat: `extractive-offline-v1`
- chunking: 400 tokens / 60 overlap; k=5; similarity threshold=0.0

## Retrieval

| mode | precision@5 | recall@5 | mrr | hit@5 | ndcg@5 | latency_p50_ms | latency_p95_ms |
|---|---|---|---|---|---|---|---|
| semantic | 0.2828 | 0.931 | 0.8736 | 0.931 | 0.6219 | 2.59 | 3.01 |
| keyword | 0.2552 | 0.8448 | 0.5799 | 0.8621 | 0.4722 | 2.54 | 2.9 |
| hybrid | 0.2897 | 0.9483 | 0.842 | 0.9655 | 0.6152 | 5.02 | 5.97 |

## Generation

| metric | value |
|---|---|
| answer_rate_answerable | 0.7586 |
| abstention_rate_unanswerable | 1.0 |
| citation_precision | 0.947 |
| faithfulness | n/a |
| answer_relevancy | n/a |
| latency_p50_ms | 5.63 |
| latency_p95_ms | 6.83 |
| mean_prompt_tokens | 1160.2 |
| mean_completion_tokens | 54.2 |
| mean_embedding_tokens | 1.0 |
| mean_cost_usd_per_query | 0.0 |
| total_cost_usd | 0.0 |
