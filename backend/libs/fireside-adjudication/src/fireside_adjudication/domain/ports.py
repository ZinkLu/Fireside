"""裁定端口（12-adjudication.md §3.1）。本包没有自己的仓储：结果都是 channel 的事件（``AdjudicationRepos``）。"""

from __future__ import annotations

import hashlib
import logging
import random
import secrets
from collections.abc import Mapping, Sequence
from typing import Any, ClassVar, Protocol

from fireside_channel.domain.ports import ChannelRepos
from fireside_kernel.ids import EntityId

from fireside_adjudication.domain.model import CheckRequest, CheckResult

logger = logging.getLogger(__name__)


class Rng(Protocol):
    def roll(self, sides: int) -> int: ...  # 1..sides


class SeededRng:
    """确定性骰子：同种子同序列（测试 / bench / ``debug.deterministic_dice``）。"""

    def __init__(self, seed: int | str | None) -> None:
        self.seed = seed
        self._r = random.Random(seed)  # noqa: S311 - 确定性骰子，不是密码学用途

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

    # sheet 是角色卡（开放 JSON，形状由引擎决定），所以是 Mapping[str, Any]
    def resolve(self, request: CheckRequest, sheet: Mapping[str, Any], rng: Rng) -> CheckResult: ...
    def skills(self, sheet: Mapping[str, Any]) -> Sequence[str]: ...


class CharacterProbe(Protocol):
    """world 侧满足（``fireside_rehearsal.application.cast.RepoEntityProbe``）：显示名与规则书角色卡。"""

    async def display_name(self, entity_id: EntityId | None) -> str: ...

    # 角色卡是开放结构（形状由规则引擎决定），所以是 Mapping[str, Any]
    async def sheet(self, entity_id: EntityId) -> Mapping[str, Any]: ...


class AdjudicationRepos(ChannelRepos, Protocol):
    """裁定只写 channel 的事件 / 子场次。"""
