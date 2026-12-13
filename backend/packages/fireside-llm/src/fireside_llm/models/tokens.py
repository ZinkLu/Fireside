"""Estimate request sizes before sending them to a provider."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

PER_MESSAGE_OVERHEAD = 4

#: CJK prose typically uses 0.8 to 1.3 cl100k tokens per character.
#: Use a conservative estimate for context limits and prices.
CJK_TOKENS_PER_CHAR = 1.35


def _is_cjk(ch: str) -> bool:
    o = ord(ch)
    return 0x3000 <= o <= 0x9FFF or 0xF900 <= o <= 0xFAFF or 0xFF00 <= o <= 0xFFEF or 0x20000 <= o <= 0x2FA1F


def estimate_tokens(text: str, model_id: str | None = None) -> int:
    """Estimate text tokens for a model."""
    if not text:
        return 0
    cjk = sum(1 for ch in text if _is_cjk(ch))
    other = len(text) - cjk
    return max(1, math.ceil(cjk * CJK_TOKENS_PER_CHAR + other / 4))


def estimate_messages_tokens(messages: Sequence[Any], model_id: str | None = None) -> int:
    return sum(estimate_tokens(m.content, model_id) + PER_MESSAGE_OVERHEAD for m in messages)
