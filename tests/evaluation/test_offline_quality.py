"""Quality regression gate: runs the real evaluation harness offline (hashing embeddings,
extractive generator, in-memory store) and fails if retrieval or grounding regresses.

Thresholds sit a few points below the measured baseline recorded in
evaluation/results/offline_baseline.md, so ordinary refactors pass and real regressions
(chunking bugs, broken fusion, ACL filters dropping results, citation verification) do not.
"""

from __future__ import annotations

import pytest

from app.evaluation.runner import build_parser, main_async

pytestmark = pytest.mark.evaluation


async def test_offline_retrieval_and_grounding_quality() -> None:
    args = build_parser().parse_args(["--threshold", "0.0", "--backend", "memory"])
    report = await main_async(args)
    retrieval = report["summary"]["retrieval"]
    generation = report["summary"]["generation"]

    assert retrieval["hybrid"]["recall@5"] >= 0.90
    assert retrieval["hybrid"]["mrr"] >= 0.75
    assert retrieval["semantic"]["recall@5"] >= 0.85
    # hybrid should never be meaningfully worse than either signal alone
    assert retrieval["hybrid"]["recall@5"] >= retrieval["keyword"]["recall@5"]
    assert generation["abstention_rate_unanswerable"] == 1.0
    assert generation["citation_precision"] >= 0.90
    assert generation["answer_rate_answerable"] >= 0.65
