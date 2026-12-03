# Evaluation report - 2026-12-03T04:56:52Z

- dataset: `acme_eval_v1.jsonl` (32 questions)
- backend: `postgres`; embeddings: `text-embedding-3-small`; chat: `gpt-4.1-mini`
- chunking: 400 tokens / 60 overlap; k=5; similarity threshold=0.0

## Retrieval

| mode | precision@5 | recall@5 | mrr | hit@5 | ndcg@5 | latency_p50_ms | latency_p95_ms |
|---|---|---|---|---|---|---|---|
| semantic | 0.4345 | 1.0 | 0.9655 | 1.0 | 0.8645 | 376.19 | 600.21 |
| keyword | 0.3379 | 1.0 | 0.9598 | 1.0 | 0.7289 | 47.92 | 48.72 |
| hybrid | 0.3793 | 1.0 | 1.0 | 1.0 | 0.8005 | 92.0 | 92.77 |
| hybrid+rerank | 0.4069 | 1.0 | 1.0 | 1.0 | 0.8403 | 2973.59 | 6126.48 |

## Generation

| metric | value |
|---|---|
| answer_rate_answerable | 1.0 |
| abstention_rate_unanswerable | 1.0 |
| citation_precision | 1.0 |
| faithfulness | 1.0 |
| answer_relevancy | 0.8782 |
| latency_p50_ms | 4080.94 |
| latency_p95_ms | 5081.21 |
| mean_prompt_tokens | 3880.1 |
| mean_completion_tokens | 229.6 |
| mean_embedding_tokens | 1.0 |
| mean_cost_usd_per_query | 0.001919 |
| total_cost_usd | 0.061421 |
