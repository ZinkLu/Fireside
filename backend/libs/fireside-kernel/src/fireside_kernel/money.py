"""Integer accounting in USD micros."""

from __future__ import annotations

from typing import NewType

UsdMicros = NewType("UsdMicros", int)

USD = 1_000_000


def cost_from_tokens(tokens: int, price_per_million: int | None) -> UsdMicros:
    """Compute the charge using integer token counts and rates."""
    if not price_per_million or tokens <= 0:
        return UsdMicros(0)
    return UsdMicros((tokens * price_per_million + 500_000) // 1_000_000)
