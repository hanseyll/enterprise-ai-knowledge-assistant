# Evaluation report - 2026-12-03T00:20:40Z

- dataset: `acme_eval_v1.jsonl` (32 questions)
- backend: `memory`; embeddings: `hashing-v1-1536`; chat: `extractive-offline-v1`
- chunking: 400 tokens / 60 overlap; k=5; similarity threshold=0.0

## Retrieval

| mode | precision@5 | recall@5 | mrr | hit@5 | ndcg@5 | latency_p50_ms | latency_p95_ms |
|---|---|---|---|---|---|---|---|
| semantic | 0.2828 | 0.931 | 0.8736 | 0.931 | 0.6219 | 2.47 | 2.86 |
| keyword | 0.2552 | 0.8448 | 0.5799 | 0.8621 | 0.4722 | 2.49 | 2.76 |
| hybrid | 0.2897 | 0.9483 | 0.842 | 0.9655 | 0.6152 | 4.88 | 5.14 |
| hybrid+rerank | 0.3034 | 0.9655 | 0.9483 | 0.9655 | 0.6813 | 5.68 | 6.01 |

## Generation

| metric | value |
|---|---|
| answer_rate_answerable | 0.7931 |
| abstention_rate_unanswerable | 1.0 |
| citation_precision | 0.9638 |
| faithfulness | n/a |
| answer_relevancy | n/a |
| latency_p50_ms | 6.12 |
| latency_p95_ms | 6.72 |
| mean_prompt_tokens | 3900.3 |
| mean_completion_tokens | 374.3 |
| mean_embedding_tokens | 1.0 |
| mean_cost_usd_per_query | 0.0 |
| total_cost_usd | 0.0 |
