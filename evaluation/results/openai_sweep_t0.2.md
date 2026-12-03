# Evaluation report - 2026-12-03T04:59:14Z

- dataset: `acme_eval_v1.jsonl` (32 questions)
- backend: `postgres`; embeddings: `text-embedding-3-small`; chat: `gpt-4.1-mini`
- chunking: 400 tokens / 60 overlap; k=5; similarity threshold=0.2

## Retrieval

| mode | precision@5 | recall@5 | mrr | hit@5 | ndcg@5 | latency_p50_ms | latency_p95_ms |
|---|---|---|---|---|---|---|---|
| semantic | 0.4345 | 1.0 | 0.9655 | 1.0 | 0.8645 | 359.95 | 488.05 |
| hybrid | 0.4207 | 1.0 | 1.0 | 1.0 | 0.8445 | 91.96 | 92.77 |

## Generation

| metric | value |
|---|---|
| answer_rate_answerable | 1.0 |
| abstention_rate_unanswerable | 1.0 |
| citation_precision | 1.0 |
| faithfulness | n/a |
| answer_relevancy | n/a |
| latency_p50_ms | 1240.44 |
| latency_p95_ms | 2288.18 |
| mean_prompt_tokens | 1116.9 |
| mean_completion_tokens | 44.4 |
| mean_embedding_tokens | 1.0 |
| mean_cost_usd_per_query | 0.000518 |
| total_cost_usd | 0.016571 |
