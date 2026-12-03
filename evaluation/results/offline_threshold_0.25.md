# Evaluation report - 2026-12-03T00:27:38Z

- dataset: `acme_eval_v1.jsonl` (32 questions)
- backend: `memory`; embeddings: `hashing-v1-1536`; chat: `extractive-offline-v1`
- chunking: 400 tokens / 60 overlap; k=5; similarity threshold=0.25

## Retrieval

| mode | precision@5 | recall@5 | mrr | hit@5 | ndcg@5 | latency_p50_ms | latency_p95_ms |
|---|---|---|---|---|---|---|---|
| semantic | 0.0276 | 0.1379 | 0.1379 | 0.1379 | 0.0747 | 2.5 | 2.9 |
| keyword | 0.2552 | 0.8448 | 0.5799 | 0.8621 | 0.4722 | 2.56 | 3.11 |
| hybrid | 0.2552 | 0.8448 | 0.5799 | 0.8621 | 0.4722 | 5.05 | 7.04 |

## Generation

| metric | value |
|---|---|
| answer_rate_answerable | 0.6897 |
| abstention_rate_unanswerable | 1.0 |
| citation_precision | 0.9417 |
| faithfulness | n/a |
| answer_relevancy | n/a |
| latency_p50_ms | 5.72 |
| latency_p95_ms | 6.19 |
| mean_prompt_tokens | 1231.9 |
| mean_completion_tokens | 53.9 |
| mean_embedding_tokens | 1.0 |
| mean_cost_usd_per_query | 0.0 |
| total_cost_usd | 0.0 |
