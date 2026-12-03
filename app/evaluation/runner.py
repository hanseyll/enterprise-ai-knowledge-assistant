"""Offline/online evaluation harness.

    python -m app.evaluation.runner                      # offline: hashing + extractive, memory
    python -m app.evaluation.runner --backend postgres   # against DATABASE_URL
    EMBEDDING_PROVIDER=openai CHAT_PROVIDER=openai OPENAI_API_KEY=... \
        python -m app.evaluation.runner --ragas           # real models + Ragas judges

Every number in the report is measured in this run; the report records the exact
configuration (providers, models, chunking, thresholds) so results are reproducible.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import platform
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from app.application.rag import RagOptions
from app.container import Container, build_container
from app.core.config import DatabaseBackend, SearchMode, Settings
from app.core.logging import configure_logging
from app.domain.entities import DocumentStatus, Principal, Role, SearchFilters, Visibility
from app.domain.errors import DuplicateDocumentError
from app.evaluation import metrics as m

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATASET = ROOT / "evaluation" / "datasets" / "acme_eval_v1.jsonl"
DEFAULT_CORPUS = ROOT / "data" / "sample_corpus"
EVALUATOR = Principal("eval-runner", "evaluation", frozenset({Role.ADMIN}))


@dataclass(frozen=True, slots=True)
class EvalItem:
    id: str
    category: str
    question: str
    expected_documents: list[str]
    reference_answer: str | None

    @property
    def answerable(self) -> bool:
        return bool(self.expected_documents)


@dataclass(slots=True)
class RetrievalRow:
    id: str
    category: str
    mode: str
    retrieved: list[str]
    precision: float
    recall: float
    rr: float
    hit: float
    ndcg: float
    latency_ms: float


@dataclass(slots=True)
class AnswerRow:
    id: str
    category: str
    answerable: bool
    insufficient_evidence: bool
    cited_documents: list[str]
    citation_precision: float | None
    answer: str
    latency_ms: float
    prompt_tokens: int
    completion_tokens: int
    embedding_tokens: int
    cost_usd: float
    faithfulness: float | None = None
    answer_relevancy: float | None = None
    flags: list[str] = field(default_factory=list)


def load_dataset(path: Path) -> list[EvalItem]:
    items = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            items.append(EvalItem(**json.loads(line)))
    return items


def corpus_files(corpus: Path) -> list[Path]:
    return sorted(p for p in corpus.iterdir() if p.is_file())


async def ingest_corpus(
    container: Container, files: list[Path]
) -> tuple[dict[UUID, str], dict[str, int]]:
    """Ingest every file once; returns (document_id -> filename, filename -> chunk count)."""
    mapping: dict[UUID, str] = {}
    chunk_counts: dict[str, int] = {}
    for path in files:
        try:
            doc = await container.documents.upload(
                EVALUATOR,
                filename=path.name,
                data=path.read_bytes(),
                title=path.stem.replace("_", " ").title(),
                visibility=Visibility.TENANT,
                allowed_groups=(),
                tags=("evaluation",),
            )
            doc_id = doc.id
        except DuplicateDocumentError as exc:  # postgres backend, previous run
            doc_id = UUID(exc.existing_id)
            await container.documents.reprocess(EVALUATOR, doc_id)
        outcome = await container.ingestion.process_document(doc_id)
        if outcome is None or outcome.status is not DocumentStatus.READY:
            raise RuntimeError(f"ingestion failed for {path.name}: {outcome}")
        mapping[doc_id] = path.name
        chunk_counts[path.name] = outcome.chunk_count
    return mapping, chunk_counts


async def evaluate_retrieval(
    container: Container,
    items: list[EvalItem],
    names: dict[UUID, str],
    chunk_counts: dict[str, int],
    *,
    modes: list[SearchMode],
    k: int,
    threshold: float,
    rerank: bool,
) -> list[RetrievalRow]:
    rows = []
    for mode in modes:
        for item in (i for i in items if i.answerable):
            started = time.perf_counter()
            result = await container.retrieval.retrieve(
                EVALUATOR,
                item.question,
                top_k=k,
                mode=mode,
                filters=SearchFilters(),
                similarity_threshold=threshold,
                rerank=rerank,
            )
            latency = (time.perf_counter() - started) * 1000
            docs = [names.get(c.document_id, "?") for c in result.chunks]
            expected = set(item.expected_documents)
            rows.append(
                RetrievalRow(
                    id=item.id,
                    category=item.category,
                    mode=mode.value + ("+rerank" if rerank else ""),
                    retrieved=docs,
                    precision=m.precision_at_k(docs, expected, k),
                    recall=m.recall_at_k(docs, expected, k),
                    rr=m.reciprocal_rank(docs, expected),
                    hit=m.hit_at_k(docs, expected, k),
                    ndcg=m.ndcg_at_k(
                        docs, expected, k, sum(chunk_counts.get(d, 0) for d in expected)
                    ),
                    latency_ms=round(latency, 2),
                )
            )
    return rows


async def evaluate_answers(
    container: Container,
    items: list[EvalItem],
    names: dict[UUID, str],
    options: RagOptions,
) -> tuple[list[AnswerRow], dict[str, list[str]]]:
    """Returns per-question rows and the retrieved contexts (for LLM judges)."""
    rows: list[AnswerRow] = []
    contexts: dict[str, list[str]] = {}
    embedding_model = container.embedder.model
    for item in items:
        answer = await container.rag.answer(EVALUATOR, item.question, options)
        cited = [names.get(c.document_id, "?") for c in answer.citations]
        expected = set(item.expected_documents)
        citation_precision = (
            sum(1 for d in cited if d in expected) / len(cited) if cited and expected else None
        )
        chat_usage = [u for u in answer.usage if u.model != embedding_model]
        rows.append(
            AnswerRow(
                id=item.id,
                category=item.category,
                answerable=item.answerable,
                insufficient_evidence=answer.insufficient_evidence,
                cited_documents=cited,
                citation_precision=citation_precision,
                answer=answer.answer,
                latency_ms=answer.latency_ms.get("total", 0.0),
                prompt_tokens=sum(u.prompt_tokens for u in chat_usage),
                completion_tokens=sum(u.completion_tokens for u in chat_usage),
                embedding_tokens=sum(
                    u.prompt_tokens for u in answer.usage if u.model == embedding_model
                ),
                cost_usd=answer.cost_usd,
                flags=answer.flags,
            )
        )
        contexts[item.id] = [c.content for c in answer.retrieved]
    return rows, contexts


async def judge_with_ragas(
    settings: Settings,
    items: list[EvalItem],
    rows: list[AnswerRow],
    contexts: dict[str, list[str]],
) -> None:
    """Faithfulness and answer relevancy with Ragas LLM judges (requires OpenAI)."""
    import openai
    from ragas.embeddings import OpenAIEmbeddings
    from ragas.llms import llm_factory
    from ragas.metrics.collections import AnswerRelevancy, Faithfulness

    if settings.openai_api_key is None:
        raise SystemExit("--ragas requires OPENAI_API_KEY")
    client = openai.AsyncOpenAI(api_key=settings.openai_api_key.get_secret_value())
    llm = llm_factory(settings.chat_model, client=client)
    embeddings = OpenAIEmbeddings(client=client, model=settings.embedding_model)
    faithfulness = Faithfulness(llm=llm)
    relevancy = AnswerRelevancy(llm=llm, embeddings=embeddings)
    by_id = {i.id: i for i in items}
    for row in rows:
        if not row.answerable or row.insufficient_evidence:
            continue
        question = by_id[row.id].question
        f = await faithfulness.ascore(
            user_input=question, response=row.answer, retrieved_contexts=contexts[row.id]
        )
        r = await relevancy.ascore(user_input=question, response=row.answer)
        row.faithfulness = float(f.value)
        row.answer_relevancy = float(r.value)
    await client.close()


def summarize(retrieval: list[RetrievalRow], answers: list[AnswerRow], k: int) -> dict[str, Any]:
    by_mode: dict[str, dict[str, float]] = {}
    for mode in dict.fromkeys(r.mode for r in retrieval):
        rows = [r for r in retrieval if r.mode == mode]
        by_mode[mode] = {
            f"precision@{k}": round(m.mean([r.precision for r in rows]), 4),
            f"recall@{k}": round(m.mean([r.recall for r in rows]), 4),
            "mrr": round(m.mean([r.rr for r in rows]), 4),
            f"hit@{k}": round(m.mean([r.hit for r in rows]), 4),
            f"ndcg@{k}": round(m.mean([r.ndcg for r in rows]), 4),
            "latency_p50_ms": round(m.percentile([r.latency_ms for r in rows], 50), 2),
            "latency_p95_ms": round(m.percentile([r.latency_ms for r in rows], 95), 2),
        }
    by_category: dict[str, dict[str, float]] = {}
    for mode, cat in dict.fromkeys((r.mode, r.category) for r in retrieval):
        rows = [r for r in retrieval if r.mode == mode and r.category == cat]
        by_category[f"{mode}/{cat}"] = {
            f"recall@{k}": round(m.mean([r.recall for r in rows]), 4),
            "mrr": round(m.mean([r.rr for r in rows]), 4),
        }
    answerable = [a for a in answers if a.answerable]
    unanswerable = [a for a in answers if not a.answerable]
    cit = [a.citation_precision for a in answerable if a.citation_precision is not None]
    faith = [a.faithfulness for a in answers if a.faithfulness is not None]
    rel = [a.answer_relevancy for a in answers if a.answer_relevancy is not None]
    generation = {
        "answer_rate_answerable": round(
            m.mean([0.0 if a.insufficient_evidence else 1.0 for a in answerable]), 4
        ),
        "abstention_rate_unanswerable": round(
            m.mean([1.0 if a.insufficient_evidence else 0.0 for a in unanswerable]), 4
        ),
        "citation_precision": round(m.mean(cit), 4) if cit else None,
        "faithfulness": round(m.mean(faith), 4) if faith else None,
        "answer_relevancy": round(m.mean(rel), 4) if rel else None,
        "latency_p50_ms": round(m.percentile([a.latency_ms for a in answers], 50), 2),
        "latency_p95_ms": round(m.percentile([a.latency_ms for a in answers], 95), 2),
        "mean_prompt_tokens": round(m.mean([a.prompt_tokens for a in answers]), 1),
        "mean_completion_tokens": round(m.mean([a.completion_tokens for a in answers]), 1),
        "mean_embedding_tokens": round(m.mean([a.embedding_tokens for a in answers]), 1),
        "mean_cost_usd_per_query": round(m.mean([a.cost_usd for a in answers]), 6),
        "total_cost_usd": round(sum(a.cost_usd for a in answers), 6),
    }
    return {"retrieval": by_mode, "retrieval_by_category": by_category, "generation": generation}


def to_markdown(report: dict[str, Any]) -> str:
    cfg, summary = report["config"], report["summary"]
    lines = [
        f"# Evaluation report - {report['timestamp']}",
        "",
        f"- dataset: `{cfg['dataset']}` ({cfg['questions']} questions)",
        f"- backend: `{cfg['backend']}`; embeddings: `{cfg['embedding_model']}`; "
        f"chat: `{cfg['chat_model']}`",
        f"- chunking: {cfg['chunk_size_tokens']} tokens / {cfg['chunk_overlap_tokens']} overlap;"
        f" k={cfg['k']}; similarity threshold={cfg['similarity_threshold']}",
        "",
        "## Retrieval",
        "",
    ]
    modes = summary["retrieval"]
    if modes:
        keys = list(next(iter(modes.values())).keys())
        lines.append("| mode | " + " | ".join(keys) + " |")
        lines.append("|---|" + "---|" * len(keys))
        for mode, vals in modes.items():
            lines.append(f"| {mode} | " + " | ".join(str(vals[x]) for x in keys) + " |")
    lines += ["", "## Generation", "", "| metric | value |", "|---|---|"]
    for key, value in summary["generation"].items():
        lines.append(f"| {key} | {'n/a' if value is None else value} |")
    return "\n".join(lines) + "\n"


async def main_async(args: argparse.Namespace) -> dict[str, Any]:
    overrides: dict[str, Any] = {"database_backend": args.backend}
    if args.chunk_size:
        overrides["chunk_size_tokens"] = args.chunk_size
    if args.chunk_overlap is not None:
        overrides["chunk_overlap_tokens"] = args.chunk_overlap
    settings = Settings(**overrides)
    configure_logging("WARNING", json=False)
    container = build_container(settings)
    threshold = args.threshold if args.threshold is not None else settings.similarity_threshold
    try:
        items = load_dataset(args.dataset)
        names, chunk_counts = await ingest_corpus(container, corpus_files(args.corpus))
        modes = [SearchMode(x) for x in args.modes]
        retrieval = await evaluate_retrieval(
            container,
            items,
            names,
            chunk_counts,
            modes=modes,
            k=args.k,
            threshold=threshold,
            rerank=False,
        )
        if args.rerank:
            retrieval += await evaluate_retrieval(
                container,
                items,
                names,
                chunk_counts,
                modes=[SearchMode.HYBRID],
                k=args.k,
                threshold=threshold,
                rerank=True,
            )
        options = RagOptions(
            top_k=args.k,
            mode=SearchMode(args.answer_mode),
            similarity_threshold=threshold,
            rerank=args.rerank,
            rewrite=False,
        )
        answers, contexts = await evaluate_answers(container, items, names, options)
        if args.ragas:
            await judge_with_ragas(settings, items, answers, contexts)
    finally:
        await container.aclose()

    report = {
        "timestamp": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "config": {
            "dataset": args.dataset.name,
            "questions": len(items),
            "backend": settings.database_backend.value,
            "embedding_model": container.embedder.model,
            "chat_model": container.chat_model.model,
            "chunk_size_tokens": settings.chunk_size_tokens,
            "chunk_overlap_tokens": settings.chunk_overlap_tokens,
            "k": args.k,
            "similarity_threshold": threshold,
            "answer_mode": args.answer_mode,
            "rerank": args.rerank,
            "python": platform.python_version(),
        },
        "summary": summarize(retrieval, answers, args.k),
        "retrieval_rows": [asdict(r) for r in retrieval],
        "answer_rows": [asdict(a) for a in answers],
    }
    return report


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Evaluate retrieval and answer quality")
    p.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    p.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    p.add_argument("--backend", choices=[b.value for b in DatabaseBackend], default="memory")
    p.add_argument("--modes", nargs="+", default=["semantic", "keyword", "hybrid"])
    p.add_argument("--answer-mode", default="hybrid")
    p.add_argument("-k", type=int, default=5)
    p.add_argument("--threshold", type=float, default=None)
    p.add_argument("--chunk-size", type=int, default=None)
    p.add_argument("--chunk-overlap", type=int, default=None)
    p.add_argument("--rerank", action="store_true", help="also evaluate LLM reranking")
    p.add_argument("--ragas", action="store_true", help="faithfulness/relevancy via Ragas")
    p.add_argument("--output", type=Path, default=ROOT / "evaluation" / "results")
    p.add_argument("--name", default=None, help="report file stem")
    return p


def main() -> None:
    args = build_parser().parse_args()
    report = asyncio.run(main_async(args))
    args.output.mkdir(parents=True, exist_ok=True)
    stem = (
        args.name or f"{report['timestamp'].replace(':', '')}_{report['config']['embedding_model']}"
    )
    (args.output / f"{stem}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    markdown = to_markdown(report)
    (args.output / f"{stem}.md").write_text(markdown, encoding="utf-8")
    print(markdown)
    print(f"Saved: {args.output / stem}.json/.md")


if __name__ == "__main__":
    main()
