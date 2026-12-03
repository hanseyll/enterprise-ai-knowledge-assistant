from __future__ import annotations

import pytest

from app.evaluation import metrics as m


def test_precision_recall_rr_hit() -> None:
    retrieved = ["a", "x", "b", "a", "y"]
    expected = {"a", "b"}
    assert m.precision_at_k(retrieved, expected, 5) == pytest.approx(3 / 5)
    assert m.precision_at_k(["a"], expected, 5) == pytest.approx(1 / 5)  # denominator is k
    assert m.recall_at_k(retrieved, expected, 2) == pytest.approx(1 / 2)
    assert m.recall_at_k(retrieved, expected, 3) == 1.0
    assert m.reciprocal_rank(["x", "y", "b"], expected) == pytest.approx(1 / 3)
    assert m.reciprocal_rank(["x"], expected) == 0.0
    assert m.hit_at_k(["x", "a"], expected, 1) == 0.0
    assert m.hit_at_k(["x", "a"], expected, 2) == 1.0


def test_ndcg_is_bounded_by_available_relevant_chunks() -> None:
    assert m.ndcg_at_k(["a", "x", "x"], {"a"}, 3, relevant_total=1) == 1.0
    assert m.ndcg_at_k(["x", "a"], {"a"}, 2, relevant_total=1) == pytest.approx(1 / 1.5849625)
    assert m.ndcg_at_k(["x"], {"a"}, 3, relevant_total=0) == 0.0


def test_percentile_and_mean() -> None:
    values = [float(v) for v in range(1, 101)]
    assert m.percentile(values, 50) == 50
    assert m.percentile(values, 95) == 95
    assert m.percentile([], 95) == 0.0
    assert m.mean([1, 2, 3]) == 2
