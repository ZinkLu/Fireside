"""token 估算（02-llm.md §4 models/tokens.py）：无 tokenizer 时用字符经验值。"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

PER_MESSAGE_OVERHEAD = 4


def _is_cjk(ch: str) -> bool:
    o = ord(ch)
    return 0x3000 <= o <= 0x9FFF or 0xF900 <= o <= 0xFAFF or 0xFF00 <= o <= 0xFFEF or 0x20000 <= o <= 0x2FA1F


def estimate_tokens(text: str, model_id: str | None = None) -> int:
    """含 CJK 时按 chars/2.5（经验值，偏保守），纯拉丁文按 chars/4。"""
    if not text:
        return 0
    cjk = sum(1 for ch in text if _is_cjk(ch))
    if cjk:
        return max(1, math.ceil(len(text) / 2.5))
    return max(1, math.ceil(len(text) / 4))


def estimate_messages_tokens(messages: Sequence[Any], model_id: str | None = None) -> int:
    return sum(estimate_tokens(m.content, model_id) + PER_MESSAGE_OVERHEAD for m in messages)
