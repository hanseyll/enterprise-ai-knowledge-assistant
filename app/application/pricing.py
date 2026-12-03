"""Token-based cost estimation.

Default prices are USD per 1M tokens as published on OpenAI's pricing page (standard tier,
uncached input) at the time of writing. Prices change: verify them and override with the
``PRICING_OVERRIDES`` environment variable instead of editing code. Unknown models are
costed at 0 and logged, so a missing price never breaks a request but is visible.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

import structlog

from app.domain.entities import TokenUsage

log = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class ModelPrice:
    input_per_million: float
    output_per_million: float = 0.0


DEFAULT_PRICES: dict[str, ModelPrice] = {
    "gpt-4.1": ModelPrice(2.00, 8.00),
    "gpt-4.1-mini": ModelPrice(0.40, 1.60),
    "gpt-4.1-nano": ModelPrice(0.10, 0.40),
    "gpt-4o": ModelPrice(2.50, 10.00),
    "gpt-4o-mini": ModelPrice(0.15, 0.60),
    "text-embedding-3-small": ModelPrice(0.02),
    "text-embedding-3-large": ModelPrice(0.13),
}


class CostCalculator:
    def __init__(self, overrides: Mapping[str, Mapping[str, float]] | None = None) -> None:
        self._prices = dict(DEFAULT_PRICES)
        for model, price in (overrides or {}).items():
            self._prices[model] = ModelPrice(price.get("input", 0.0), price.get("output", 0.0))

    def price_for(self, model: str) -> ModelPrice | None:
        if model in self._prices:
            return self._prices[model]
        # Provider responses carry dated snapshots, e.g. "gpt-4.1-mini-2025-04-14".
        candidates = [m for m in self._prices if model.startswith(m + "-")]
        return self._prices[max(candidates, key=len)] if candidates else None

    def cost(self, usage: TokenUsage) -> float:
        price = self.price_for(usage.model)
        if price is None:
            if usage.total_tokens and not usage.model.startswith(("hashing-", "extractive-")):
                log.warning("pricing.unknown_model", model=usage.model)
            return 0.0
        return (
            usage.prompt_tokens * price.input_per_million
            + usage.completion_tokens * price.output_per_million
        ) / 1_000_000

    def total(self, usages: Iterable[TokenUsage]) -> float:
        return round(sum(self.cost(u) for u in usages), 8)
