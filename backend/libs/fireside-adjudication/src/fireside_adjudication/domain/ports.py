"""裁定端口（12-adjudication.md §3.1）。本包没有仓储：结果都是 channel 的事件。"""

from __future__ import annotations

import hashlib
import logging
import random
import secrets
from collections.abc import Mapping, Sequence
from typing import Any, ClassVar, Protocol

from fireside_adjudication.domain.model import CheckRequest, CheckResult

logger = logging.getLogger(__name__)


class Rng(Protocol):
    def roll(self, sides: int) -> int: ...  # 1..sides


class SeededRng:
    """确定性骰子：同种子同序列（测试 / bench / ``debug.deterministic_dice``）。"""

    def __init__(self, seed: int | str | None) -> None:
        self.seed = seed
        self._r = random.Random(seed)

    def roll(self, sides: int) -> int:
        if sides < 1:
            raise ValueError("sides must be >= 1")
        return self._r.randint(1, sides)


class SystemRng:
    """生产缺省：OS 熵。"""

    def roll(self, sides: int) -> int:
        if sides < 1:
            raise ValueError("sides must be >= 1")
        return secrets.randbelow(sides) + 1


def seed_for(*parts: object) -> int:
    """``SeededRng(seed_for(run_id, seq))``：跨进程稳定（不用 ``hash()``）。"""
    h = hashlib.sha256("\x1f".join(str(p) for p in parts).encode("utf-8")).digest()
    return int.from_bytes(h[:8], "big")


class RulesEngine(Protocol):
    """扩展点：entry point 组 ``fireside.rules_engines``。"""

    name: ClassVar[str]

    def resolve(self, request: CheckRequest, sheet: Mapping[str, Any], rng: Rng) -> CheckResult: ...
    def skills(self, sheet: Mapping[str, Any]) -> Sequence[str]: ...
