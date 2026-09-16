from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP


MILLION = Decimal("1000000")


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int
    output_tokens: int
    cached_input_tokens: int = 0
    reasoning_tokens: int = 0

    def __post_init__(self) -> None:
        if min(self.input_tokens, self.output_tokens, self.cached_input_tokens, self.reasoning_tokens) < 0:
            raise ValueError("token counts cannot be negative")
        if self.cached_input_tokens > self.input_tokens:
            raise ValueError("cached input cannot exceed total input")


@dataclass(frozen=True)
class PriceCard:
    version: str
    input_per_million: Decimal
    output_per_million: Decimal
    cached_input_per_million: Decimal = Decimal("0")
    currency: str = "USD"


@dataclass(frozen=True)
class CostEstimate:
    amount: Decimal
    currency: str
    price_card_version: str


def estimate_llm_cost(usage: TokenUsage, price: PriceCard) -> CostEstimate:
    uncached_input = usage.input_tokens - usage.cached_input_tokens
    amount = (
        Decimal(uncached_input) * price.input_per_million
        + Decimal(usage.cached_input_tokens) * price.cached_input_per_million
        + Decimal(usage.output_tokens) * price.output_per_million
    ) / MILLION
    return CostEstimate(
        amount=amount.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP),
        currency=price.currency,
        price_card_version=price.version,
    )
