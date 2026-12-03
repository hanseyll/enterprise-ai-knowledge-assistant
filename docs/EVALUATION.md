# Evaluation

> **Honesty note.** Every number on this page was produced by `app/evaluation/runner.py` in
> this repository, and the raw per-question results are committed under `evaluation/results/`.
> The offline runs use the deterministic hashing embedder and the extractive stand-in
> generator (ADR 0007); they measure the *pipeline* (chunking, fusion, ACL, citation
> verification), not model quality. The section "Results: OpenAI models" is a run with
> `text-embedding-3-small`, `gpt-4.1-mini` and Ragas judges on PostgreSQL + pgvector.
> Costs there come from the app's own token accounting and price table, not from an
> OpenAI invoice.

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

## Results: OpenAI models (PostgreSQL + pgvector)

Configuration: `text-embedding-3-small` (1536-d), `gpt-4.1-mini`, PostgreSQL 17 +
pgvector 0.8.7 (Docker Compose), 400/60-token chunks, k=5, threshold 0.0, Ragas 0.4.4
with `gpt-4.1-mini` as judge. Run on 2026-12-03. Report:
`evaluation/results/openai_postgres_baseline.md`.

| mode | precision@5 | recall@5 | MRR | nDCG@5 | p50 ms |
|---|---|---|---|---|---|
| semantic | 0.434 | 1.000 | 0.966 | **0.865** | 376 |
| keyword | 0.338 | 1.000 | 0.960 | 0.729 | 48 |
| **hybrid (RRF)** | 0.379 | 1.000 | **1.000** | 0.801 | 92 |
| hybrid + LLM rerank | 0.407 | 1.000 | 1.000 | 0.840 | 2,974 |

Semantic latency includes the query-embedding API call; the hybrid row reuses the cached
query embedding (`query_embedding_cache_ttl_seconds`), so it shows search time only.

Generation (hybrid + rerank, 32 questions):

| metric | value |
|---|---|
| answer rate (answerable) | 1.00 |
| abstention rate (unanswerable) | 1.00 |
| citation precision | 1.00 |
| Ragas faithfulness | 1.00 (29 answers judged) |
| Ragas answer relevancy | 0.88 |
| latency p50 / p95 | 4.1 s / 5.1 s |
| mean tokens per query | 3,880 prompt + 230 completion |
| cost | $0.0019 per query, $0.061 for the run (excluding Ragas judge calls) |

Without rerank (`evaluation/results/openai_sweep_t0.0.md`) the generation metrics are
the same (1.00 / 1.00 / 1.00) with ~1,120 prompt tokens and **$0.0005 per query**: on
this corpus the LLM reranker costs ~4x more per question for a ranking that hybrid search
already gets right (MRR 1.00).

### Findings with real models

1. **Dense embeddings close the paraphrase gap.** Semantic recall@5 on paraphrase
   questions goes from 0.67 (hashing) to **1.00**, MRR from 0.58 to 0.92.
2. **`SIMILARITY_THRESHOLD` calibrated for `text-embedding-3-small`** (no rerank, reports
   `openai_sweep_t*.md`):

   | threshold | semantic recall@5 | semantic MRR | hybrid recall@5 | answers / abstentions |
   |---|---|---|---|---|
   | 0.0 | 1.000 | 0.966 | 1.000 | 1.00 / 1.00 |
   | 0.2 | 1.000 | 0.966 | 1.000 | 1.00 / 1.00 |
   | 0.3 | 1.000 | 0.966 | 1.000 | 1.00 / 1.00 |
   | 0.4 | 0.828 | 0.828 | 1.000 | 1.00 / 1.00 |
   | 0.5 | 0.534 | 0.552 | 1.000 | 1.00 / 1.00 |

   Semantic recall holds up to 0.3 and breaks at 0.4, so the default **0.25** (used by
   the live demo) is confirmed with a margin. Hybrid is unaffected because keyword hits
   still pass. Abstention is 1.00 even at 0.0: the model abstains on its own, so the
   threshold mainly trims weak context (prompt tokens fall ~7% from 0.0 to 0.4).
3. **The corpus is now too easy to rank the modes.** Every mode reaches recall@5 = 1.00
   with real embeddings. A larger corpus with harder, less lexical questions is needed to
   measure hybrid's and the reranker's value; until then these are ceiling results on 10
   short documents, not general quality claims.
4. **Answer relevancy is the one metric below 1.0, and partly a judge artifact.** The
   lowest scores are paraphrase questions with correct, faithful answers: "Is there money
   for attending conferences?" → "Yes, each employee has an annual learning budget of
   1,500 USD…" scored 0.39. Ragas generates questions back from the answer and compares
   embeddings, which penalises short answers and extra context (p01 also mentions
   parental leave). Read it as a signal for verbosity, not correctness.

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

Generation (extractive stand-in, hybrid + rerank): answer rate 0.79 on answerable questions,
**abstention rate 1.00** on unanswerable ones, citation precision 0.96, mean prompt size
~3,900 tokens per query. That total includes the rerank prompt. Without rerank (same
configuration, `evaluation/results/sweep_t0.0_c400.md`): answer rate 0.76, citation
precision 0.95, ~1,160 prompt tokens. Cost is $0 because no paid model was called. Six answerable questions got no answer. Five of
them are paraphrase or multi-document questions, where sentence-overlap extraction can't
bridge the wording gap. That is the job a real LLM is for.

### Findings

1. **The similarity threshold is embedding-model specific.** With the default
   `SIMILARITY_THRESHOLD=0.25` (calibrated for OpenAI `text-embedding-3-*`), the hashing
   embedder's cosine scores fall below the threshold and semantic recall@5 collapses to
   **0.14**. Hybrid then degrades to keyword-only (0.84). Report:
   `evaluation/results/offline_threshold_0.25.md`. Calibrate the threshold per model on a
   labelled set; never copy it between models.
2. **On the in-memory backend, hybrid beats either signal alone on recall** (0.95 vs
   0.93 / 0.84). That result does not carry over to PostgreSQL: see finding 5. RRF needs no
   score calibration.
3. **Paraphrase is the weak spot of lexical methods**, as expected (0.67 recall for the
   hashing embedder). This is the gap dense neural embeddings close. Re-run with OpenAI
   embeddings to quantify it.
4. **Chunk size trades recall against context cost** (hybrid, threshold 0.0):

   | chunk / overlap | hybrid recall@5 | hybrid MRR | mean prompt tokens |
   |---|---|---|---|
   | 400 / 60 | 0.948 | 0.842 | 1,160 |
   | 200 / 30 | **0.983** | **0.885** | 863 |
   | 120 / 20 | 0.948 | 0.822 | 740 |

   (No rerank, so prompt tokens are the answer prompt only.) 200-token chunks were best on this small corpus and cut prompt tokens (cost) by ~30%.
   The default stays at 400 until it is validated with real embeddings on a larger corpus,
   because smaller chunks lose context for the generator.

5. **The in-memory keyword scorer understates PostgreSQL full-text search.** The same
   configuration on PostgreSQL + pgvector (`evaluation/results/postgres_baseline.md`):

   | mode | recall@5 | MRR | nDCG@5 | p50 ms |
   |---|---|---|---|---|
   | semantic | 0.931 | 0.874 | 0.622 | 4.5 |
   | keyword (`ts_rank`, `english`) | **1.000** | **0.960** | 0.729 | 3.5 |
   | hybrid (RRF) | **1.000** | 0.938 | 0.723 | 5.7 |
   | hybrid + rerank* | 0.966 | 0.966 | 0.727 | 6.5 |

   Semantic numbers are identical to the in-memory run, as expected: same embedder, and
   HNSW returns the exact neighbours at this size. Keyword search is far stronger
   because Postgres stems words and drops stopwords. The in-memory adapter counts raw
   term matches, so "the" and "what" score everywhere. On this corpus, where most
   questions share vocabulary with the source, Postgres keyword search alone already hits
   every expected document, and hybrid matches its recall with a slightly lower MRR. The
   corpus is too small and too lexical to show hybrid's advantage over a strong keyword
   baseline. Measure that with real embeddings and harder paraphrases. Generation metrics
   are identical to the in-memory run (answer rate 0.79, abstention 1.00, citation
   precision 0.96). Treat the in-memory backend as a fast functional stand-in, not a
   quality proxy for keyword retrieval.

## Running it

```powershell
# offline (no key, no database)
python -m app.evaluation.runner --threshold 0.0 --rerank --name my_run

# chunk-size sweep
python -m app.evaluation.runner --threshold 0.0 --chunk-size 200 --chunk-overlap 30

# against PostgreSQL + pgvector (real HNSW + ts_rank)
python -m app.evaluation.runner --backend postgres

# real models + Ragas faithfulness / answer relevancy (costs money; ~$0.06 + judge calls)
$env:OPENAI_API_KEY="sk-..."; $env:EMBEDDING_PROVIDER="openai"; $env:CHAT_PROVIDER="openai"
pip install -e ".[eval]"
python -m app.evaluation.runner --rerank --ragas --name openai_baseline
```

Changing the embedding model on the Postgres backend requires re-running migrations if the
dimension changes (ADR 0002).

Estimated cost of the OpenAI run with `gpt-4.1-mini` + `text-embedding-3-small` and the
default 400-token chunks: about 1.2k prompt and 100–200 completion tokens per answer
(~$0.0008 at the default price table). `--rerank` adds a second LLM call with roughly
2.7k prompt tokens (~$0.0011 more). That is about $0.06–$0.10 for the 32 questions, plus
Ragas judge calls (several per question). This is an estimate from token counts, not a
measured bill.

## Regression gate

`tests/evaluation/test_offline_quality.py` runs the harness in CI and fails if hybrid
recall@5 < 0.90, MRR < 0.75, abstention < 1.0, citation precision < 0.90, or if hybrid falls
below keyword-only. This catches chunking, fusion, ACL-filter and citation-verification
regressions automatically.
