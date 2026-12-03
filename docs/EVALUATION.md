# Evaluation

> **Honesty note.** Every number on this page was produced by `app/evaluation/runner.py` in
> this repository, and the raw per-question results are committed under `evaluation/results/`.
> All runs so far use the **offline** configuration: the deterministic hashing embedder
> and the extractive stand-in generator (ADR 0007), with the in-memory backend. They measure
> the *pipeline* (chunking, fusion, ACL, citation verification) with a lexical baseline. They
> are **not** measurements of OpenAI model quality. No run with real models or Ragas judges
> has been executed yet, because no API key was available in the build environment. The
> command for that run is below.

## Dataset

`evaluation/datasets/acme_eval_v1.jsonl`: 32 questions over the 10-document fictional corpus
in `data/sample_corpus/` (handbook, expense, security, incident runbook, onboarding, IT FAQ,
pricing, retention, travel, code review). Each item has `expected_documents` (relevance
labels) and a `reference_answer`.

| category | n | purpose |
|---|---|---|
| factual | 20 | direct questions with lexical overlap |
| paraphrase | 6 | different wording from the source ("time off" vs "vacation days"): stresses semantic retrieval |
| multi_doc | 3 | evidence spread over two documents |
| unanswerable | 3 | nothing in the corpus answers them: the correct behaviour is to abstain |

Relevance is labelled at **document level**: a retrieved chunk counts as relevant if it
belongs to an expected document. Labelling individual chunks would tie the dataset to one
chunking configuration.

## Metrics

| metric | definition | measured by |
|---|---|---|
| Precision@k | relevant chunks in the top k / k | runner |
| Recall@k | expected documents present in the top k / expected documents | runner |
| MRR | mean of 1/rank of the first relevant chunk | runner |
| Hit@k | at least one relevant chunk in the top k | runner |
| nDCG@k | binary-relevance DCG normalised by the ideal ranking, where the ideal is bounded by how many relevant chunks exist | runner |
| Answer rate | answerable questions that got a cited answer | runner |
| Abstention rate | unanswerable questions answered with `insufficient_evidence` | runner |
| Citation precision | cited documents that are expected documents / cited documents | runner |
| Faithfulness | share of answer claims supported by the retrieved contexts (LLM judge) | Ragas `Faithfulness`, needs `--ragas` |
| Answer relevancy | how well the answer addresses the question (LLM + embeddings) | Ragas `AnswerRelevancy`, needs `--ragas` |
| Latency p50/p95 | per retrieval call and per full answer | runner |
| Tokens / cost per query | prompt, completion and embedding tokens; cost from `app/application/pricing.py` | runner |

Precision@5 is structurally low on this corpus: most documents produce 1–2 chunks at 400
tokens, so at most 1–2 of the 5 slots *can* be relevant. Use recall, MRR and nDCG to compare
configurations.

## Results: offline baseline

Configuration: hashing-v1-1536 embeddings, extractive-offline-v1 generator, in-memory
backend, 400/60-token chunks, k=5, similarity threshold 0.0. Report:
`evaluation/results/offline_baseline.md`.

| mode | precision@5 | recall@5 | MRR | hit@5 | nDCG@5 | p50 ms |
|---|---|---|---|---|---|---|
| semantic | 0.283 | 0.931 | 0.874 | 0.931 | 0.622 | 2.5 |
| keyword | 0.255 | 0.845 | 0.580 | 0.862 | 0.472 | 2.5 |
| **hybrid (RRF)** | 0.290 | **0.948** | 0.842 | 0.966 | 0.615 | 4.9 |
| hybrid + rerank* | 0.303 | 0.966 | 0.948 | 0.966 | 0.681 | 5.7 |

\* The offline "reranker" is the extractive model's lexical-overlap scorer, not an LLM. The
row shows the reranking *mechanics* working, not LLM reranking quality.

By category (recall@5 / MRR):

| mode | factual | paraphrase | multi_doc |
|---|---|---|---|
| semantic (hashing) | 1.00 / 0.94 | **0.67 / 0.58** | 1.00 / 1.00 |
| keyword | 0.85 / 0.65 | 0.83 / 0.35 | 0.83 / 0.57 |
| hybrid | 1.00 / 0.85 | 0.83 / 0.75 | 0.83 / 1.00 |

Generation (extractive stand-in): answer rate 0.69 on answerable questions, **abstention rate
1.00** on unanswerable ones, citation precision 0.94, mean prompt size ~1,235 tokens per query.
Cost is $0 because no paid model was called. Six answerable questions got no answer. Five of
them are paraphrase or multi-document questions, where sentence-overlap extraction can't
bridge the wording gap. That is the job a real LLM is for.

### Findings

1. **The similarity threshold is embedding-model specific.** With the default
   `SIMILARITY_THRESHOLD=0.25` (calibrated for OpenAI `text-embedding-3-*`), the hashing
   embedder's cosine scores fall below the threshold and semantic recall@5 collapses to
   **0.14**. Hybrid then degrades to keyword-only (0.84). Report:
   `evaluation/results/offline_threshold_0.25.md`. Calibrate the threshold per model on a
   labelled set; never copy it between models.
2. **Hybrid beats either signal alone on recall** (0.95 vs 0.93 / 0.84): keyword rescues
   paraphrase misses of the lexical embedder and vice versa. RRF needs no score calibration.
3. **Paraphrase is the weak spot of lexical methods**, as expected (0.67 recall for the
   hashing embedder). This is the gap dense neural embeddings close. Re-run with OpenAI
   embeddings to quantify it.
4. **Chunk size trades recall against context cost** (hybrid, threshold 0.0):

   | chunk / overlap | hybrid recall@5 | hybrid MRR | mean prompt tokens |
   |---|---|---|---|
   | 400 / 60 | 0.948 | 0.842 | 1,235 |
   | 200 / 30 | **0.983** | **0.885** | 863 |
   | 120 / 20 | 0.948 | 0.822 | 740 |

   200-token chunks were best on this small corpus and cut prompt tokens (cost) by ~30%.
   The default stays at 400 until it is validated with real embeddings on a larger corpus,
   because smaller chunks lose context for the generator.

## Running it

```powershell
# offline (no key, no database)
python -m app.evaluation.runner --threshold 0.0 --rerank --name my_run

# chunk-size sweep
python -m app.evaluation.runner --threshold 0.0 --chunk-size 200 --chunk-overlap 30

# against PostgreSQL + pgvector (real HNSW + ts_rank)
python -m app.evaluation.runner --backend postgres

# real models + Ragas faithfulness / answer relevancy (costs money)
$env:OPENAI_API_KEY="sk-..."; $env:EMBEDDING_PROVIDER="openai"; $env:CHAT_PROVIDER="openai"
pip install -e ".[eval]"
python -m app.evaluation.runner --rerank --ragas --name openai_baseline
```

Changing the embedding model on the Postgres backend requires re-running migrations if the
dimension changes (ADR 0002).

Estimated cost of the OpenAI run with `gpt-4.1-mini` + `text-embedding-3-small` and the
default 400-token chunks: about 1.2k prompt and 100–200 completion tokens per answer, roughly
$0.0008 per query at the default price table. That is under $0.10 for the 32 questions,
plus Ragas judge calls (several per question). This is an estimate from token counts, not a
measured bill.

## Regression gate

`tests/evaluation/test_offline_quality.py` runs the harness in CI and fails if hybrid
recall@5 < 0.90, MRR < 0.75, abstention < 1.0, citation precision < 0.90, or if hybrid falls
below keyword-only. This catches chunking, fusion, ACL-filter and citation-verification
regressions automatically.
