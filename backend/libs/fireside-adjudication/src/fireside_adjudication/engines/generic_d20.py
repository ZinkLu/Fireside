"""系统中立的 d20 引擎（12-adjudication.md §4.2）。只读 ``sheet``，缺键为 0。"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Any, ClassVar

from fireside_adjudication.domain.model import (
    DEFAULT_DIFFICULTY_LABEL,
    DIFFICULTY_TABLE,
    Breakdown,
    CheckRequest,
    CheckResult,
    Critical,
)
from fireside_adjudication.domain.ports import Rng

logger = logging.getLogger(__name__)


def _as_int(v: object) -> int | None:
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, int):
        return v
    if not isinstance(v, (str, float)):
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def skill_modifier(sheet: Mapping[str, Any], skill: str) -> tuple[int, bool]:
    """``sheet.skills[skill]`` → ``sheet.attributes[skill]`` → 0。返回 (修正, 角色卡上是否有这一项)。"""
    for section in ("skills", "attributes"):
        table = sheet.get(section) if isinstance(sheet, Mapping) else None
        if isinstance(table, Mapping) and skill in table:
            v = _as_int(table[skill])
            if v is not None:
                return v, True
    return 0, False


def difficulty_of(req: CheckRequest) -> tuple[int, str | None, bool]:
    """返回 (难度, 标签, 是否缺省)。"""
    d = req.difficulty
    if d is None:
        return DIFFICULTY_TABLE[DEFAULT_DIFFICULTY_LABEL], DEFAULT_DIFFICULTY_LABEL, True
    if isinstance(d, str):
        return DIFFICULTY_TABLE[d], d, False
    return d, None, False


class GenericD20Engine:
    name: ClassVar[str] = "generic-d20"

    def resolve(self, request: CheckRequest, sheet: Mapping[str, Any], rng: Rng) -> CheckResult:
        request.validate()
        roll = rng.roll(20)
        skill_mod, known = skill_modifier(sheet or {}, request.skill)
        mods = sum(m.value for m in request.modifiers)
        difficulty, label, defaulted = difficulty_of(request)
        total = roll + skill_mod + mods
        critical: Critical = "success" if roll == 20 else "failure" if roll == 1 else "none"
        success = total >= difficulty
        if critical == "success":
            success = True
        elif critical == "failure":
            success = False
        margin = total - difficulty
        logger.debug(
            "d20 resolve skill=%s roll=%d mod=%d mods=%d total=%d dc=%d → %s crit=%s",
            request.skill,
            roll,
            skill_mod,
            mods,
            total,
            difficulty,
            success,
            critical,
        )
        return CheckResult(
            roll=roll,
            total=total,
            success=success,
            margin=margin,
            breakdown=Breakdown(
                engine=self.name,
                dice="1d20",
                skill_modifier=skill_mod,
                skill_known=known,
                modifiers=tuple(request.modifiers),
                difficulty=difficulty,
                difficulty_label=label,
                difficulty_defaulted=defaulted,
                critical=critical,
            ),
        )

    def skills(self, sheet: Mapping[str, Any]) -> Sequence[str]:
        out: list[str] = []
        for section in ("skills", "attributes"):
            table = sheet.get(section) if isinstance(sheet, Mapping) else None
            if isinstance(table, Mapping):
                out += [str(k) for k in table if str(k) not in out]
        return out
