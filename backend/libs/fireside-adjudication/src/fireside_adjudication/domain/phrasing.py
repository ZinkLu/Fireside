"""结果句与过程记录的模板化措辞（12-adjudication.md §2.3）。纯函数；模板在 templates/zh-CN/adjudication.toml。"""

from __future__ import annotations

import logging
import tomllib
from functools import lru_cache
from importlib import resources
from typing import Any

from fireside_kernel.errors import ValidationError

from fireside_adjudication.domain.model import REVEALS, CheckRequest, CheckResult

logger = logging.getLogger(__name__)

NARROW_MAX = 2
WIDE_MIN = 10


@lru_cache(maxsize=4)
def templates(locale: str = "zh-CN") -> dict[str, Any]:
    # TOML 模板表是开放结构（按节 / 键取文案），所以值是 Any
    path = resources.files("fireside_adjudication") / "templates" / locale / "adjudication.toml"
    return tomllib.loads(path.read_text(encoding="utf-8"))


def _intent(intent: str) -> str:
    return intent.strip().rstrip("。．.!！?？")


def margin_band(result: CheckResult, locale: str = "zh-CN") -> str:
    b = templates(locale)["band"]
    crit = result.breakdown.critical
    if crit == "success" and result.success:
        return b["critical_success"]
    if crit == "failure" and not result.success:
        return b["critical_failure"]
    if result.margin is None:
        return b["success"] if result.success else b["failure"]
    m = abs(result.margin)
    side = "success" if result.success else "failure"
    if m <= NARROW_MAX:
        return b[f"{side}_narrow"]
    if m >= WIDE_MIN:
        return b[f"{side}_wide"]
    return b[side]


def phrase_result(
    name: str, intent: str, result: CheckResult, reveal: str = "margin_band", locale: str = "zh-CN"
) -> str:
    """公屏结果句。``outcome_only`` 无数字；``margin_band`` 按档；``numbers`` 含合计与难度。

    手动裁定没有数字，``numbers`` / ``margin_band`` 都退回 outcome_only。
    """
    if reveal not in REVEALS:
        raise ValidationError("未知的结果公开方式", {"reveal": reveal})
    t = templates(locale)
    outcome = t["outcome"]["success" if result.success else "failure"]
    args = {"name": name, "intent": _intent(intent), "outcome": outcome}
    if reveal == "numbers" and result.total is not None and result.breakdown.difficulty is not None:
        return t["result"]["numbers"].format(**args, total=result.total, difficulty=result.breakdown.difficulty)
    if reveal == "outcome_only" or result.margin is None:
        return t["result"]["outcome_only"].format(**args)
    return t["result"]["margin_band"].format(**args, band=margin_band(result, locale))


def _signed(v: int) -> str:
    return f"+{v}" if v >= 0 else str(v)


def render_process(name: str, request: CheckRequest, result: CheckResult, locale: str = "zh-CN") -> str:
    """裁定子场次里的过程记录：全部数字与修正明细（只有驱动席看得见）。"""
    t = templates(locale)
    p = t["process"]
    bd = result.breakdown
    outcome = t["outcome"]["success" if result.success else "failure"]
    if result.roll is None:
        text = p["manual"].format(name=name, intent=_intent(request.intent), outcome=outcome, note=bd.note or "")
        return text.strip()
    mods = "、".join(f"{m.label} {_signed(m.value)}" for m in bd.modifiers) or p["no_modifiers"]
    if bd.difficulty_defaulted:
        dnote = p["difficulty_default"]
    elif bd.difficulty_label:
        dnote = p["difficulty_label"].format(label=bd.difficulty_label)
    else:
        dnote = ""
    crit = {"success": p["critical_success"], "failure": p["critical_failure"]}.get(bd.critical, "")
    return p["d20"].format(
        name=name,
        skill=request.skill,
        dice=bd.dice or "",
        roll=result.roll,
        skill_modifier=_signed(bd.skill_modifier),
        skill_note="" if bd.skill_known else p["skill_missing"],
        modifiers=mods,
        total=result.total,
        difficulty=bd.difficulty,
        difficulty_note=dnote,
        outcome=outcome,
        critical_note=crit,
    )
