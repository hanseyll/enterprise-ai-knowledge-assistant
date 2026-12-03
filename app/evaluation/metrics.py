"""Retrieval and answer metrics. Relevance is labelled at document level: a retrieved chunk
is relevant when it belongs to one of the question's expected source documents."""

from __future__ import annotations

import math
from collections.abc import Sequence


def precision_at_k(retrieved_docs: Sequence[str], expected: set[str], k: int) -> float:
    """Fraction of the top-k *slots* holding a relevant chunk (denominator is k, the standard
    IR definition, so returning fewer than k results is penalised)."""
    if k <= 0:
        return 0.0
    return sum(1 for d in retrieved_docs[:k] if d in expected) / k


def recall_at_k(retrieved_docs: Sequence[str], expected: set[str], k: int) -> float:
    """Fraction of expected documents represented in the top-k chunks."""
    if not expected:
        return 0.0
    return len(expected & set(retrieved_docs[:k])) / len(expected)


def reciprocal_rank(retrieved_docs: Sequence[str], expected: set[str]) -> float:
    for rank, doc in enumerate(retrieved_docs, start=1):
        if doc in expected:
            return 1.0 / rank
    return 0.0


def hit_at_k(retrieved_docs: Sequence[str], expected: set[str], k: int) -> float:
    return 1.0 if expected & set(retrieved_docs[:k]) else 0.0


def ndcg_at_k(
    retrieved_docs: Sequence[str], expected: set[str], k: int, relevant_total: int
) -> float:
    """Binary-relevance nDCG@k. ``relevant_total`` is the number of relevant chunks that exist
    in the corpus, so the ideal ranking is bounded by what is actually retrievable."""
    dcg = sum(1.0 / math.log2(i + 2) for i, d in enumerate(retrieved_docs[:k]) if d in expected)
    ideal = sum(1.0 / math.log2(i + 2) for i in range(min(k, relevant_total)))
    return dcg / ideal if ideal else 0.0


def percentile(values: Sequence[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(pct / 100 * len(ordered)) - 1))
    return ordered[index]


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0
