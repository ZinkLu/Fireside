"""金额：USD 微单位整数（05-cross-cutting.md §2，D-022）。"""

from __future__ import annotations

from typing import NewType

UsdMicros = NewType("UsdMicros", int)

USD = 1_000_000


def cost_from_tokens(tokens: int, price_per_million: int | None) -> UsdMicros:
    """``(tokens * price + 500_000) // 1_000_000``：四舍五入到微单位，整数运算。价格未知 → 0。"""
    if not price_per_million or tokens <= 0:
        return UsdMicros(0)
    return UsdMicros((tokens * price_per_million + 500_000) // 1_000_000)
