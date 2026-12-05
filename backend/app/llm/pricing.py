"""Cost estimates from token usage and the per-model price table in pricing.yaml."""

from decimal import Decimal
from functools import lru_cache
from pathlib import Path

import yaml

from app.llm.base import Usage

PRICING_FILE = Path(__file__).with_name("pricing.yaml")
MILLION = Decimal(1_000_000)


@lru_cache
def load_prices() -> dict[str, dict[str, Decimal]]:
    raw = yaml.safe_load(PRICING_FILE.read_text(encoding="utf-8"))["models"]
    return {
        model: {kind: Decimal(str(value)) for kind, value in rates.items()}
        for model, rates in raw.items()
    }


def estimate_cost(model: str, usage: Usage) -> Decimal | None:
    """USD estimate, or None if the model isn't in the table (never a guessed price)."""
    rates = load_prices().get(model)
    if rates is None:
        return None
    total = (
        usage.input_tokens * rates["input"]
        + usage.output_tokens * rates["output"]
        + usage.cache_read_tokens * rates.get("cache_read", rates["input"])
        + usage.cache_write_tokens * rates.get("cache_write", rates["input"])
    ) / MILLION
    return total.quantize(Decimal("0.000001"))
