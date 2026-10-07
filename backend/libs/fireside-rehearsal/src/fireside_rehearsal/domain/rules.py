"""rehearsal 纯规则（07-rehearsal.md §2）：台词识别、轴取值、计划缺省、总结校验、调用计划。"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Sequence
from dataclasses import replace

from fireside_kernel.errors import ValidationError
from fireside_kernel.ids import EventId, FactId, SeatId

from fireside_rehearsal.domain.model import (
    AXIS_VALUES,
    Achievement,
    ActPlan,
    CandidateSketch,
    Deviation,
    Phase,
    PlanOptions,
    Summary,
)

logger = logging.getLogger(__name__)

_QUOTE_PAIRS = (("「", "」"), ("“", "”"), ('"', '"'), ("『", "』"))
_SAY_VERBS = ("说", "道", "问", "答", "喊", "低声")
_NAME_COLON = re.compile(r"^\s*[\w一-鿿]{1,8}\s*[：:]", re.MULTILINE)


def looks_like_dialogue(text: str) -> bool:
    """纯规则（AC-REH-09）：成对引号且引号外 12 字内有言说动词；或 ≥ 2 行"人名：…"。只提示不拦截。"""
    if not text:
        return False
    if len(_NAME_COLON.findall(text)) >= 2:
        return True
    for left, right in _QUOTE_PAIRS:
        start = 0
        while True:
            i = text.find(left, start)
            if i < 0:
                break
            j = text.find(right, i + 1)
            if j < 0:
                break
            before = text[max(0, i - 12) : i]
            after = text[j + 1 : j + 13]
            if any(v in before or v in after for v in _SAY_VERBS):
                return True
            start = j + 1
    return False


def axis_values(axis: str, present_entity_names: Sequence[str] = ()) -> tuple[str, ...]:
    if axis in (None, "", "none"):
        raise ValidationError("要沿着一个分歧方向给建议，先选一个方向")
    if axis == "cost":
        names = tuple(dict.fromkeys(present_entity_names))
        if len(names) < 2:
            raise ValidationError("「由谁付账」至少需要两个在场的人")
        return names
    if axis not in AXIS_VALUES:
        raise ValidationError("未知的分歧方向", {"axis": axis})
    return AXIS_VALUES[axis]


def default_plan(present_seat_ids: Sequence[SeatId], *, rounds: int = 2, options: PlanOptions | None = None) -> ActPlan:
    return ActPlan(
        phases=(Phase(scope="main", rounds=rounds, seat_order=tuple(present_seat_ids)),),
        rounds_default=rounds,
        options=options or PlanOptions(),
    )


def open_with_narration(plan: ActPlan, *, narrator: bool, direction_kind: str, granularity: str) -> bool:
    if plan.options.open_with_narration is not None:
        return plan.options.open_with_narration and narrator
    return narrator and (direction_kind == "obstacle" or granularity == "scene")


def validate_summary(summary: Summary, event_ids: Iterable[EventId], fact_ids: Iterable[FactId]) -> Summary:
    """越界 id 剔除；无证据候选剔除（07-rehearsal.md §2.5）。"""
    ev = set(event_ids)
    fa = set(fact_ids)

    def keep(ids: Sequence[EventId]) -> tuple[EventId, ...]:
        return tuple(i for i in ids if i in ev)

    achievements = tuple(replace(a, evidence_event_ids=keep(a.evidence_event_ids)) for a in summary.achievement)
    deviations = tuple(replace(d, evidence_event_ids=keep(d.evidence_event_ids)) for d in summary.deviations)
    candidates: list[CandidateSketch] = []
    dropped = 0
    for c in summary.candidates:
        src = keep(c.source_event_ids)
        if not src or not c.statement.strip():
            dropped += 1
            continue
        candidates.append(replace(c, source_event_ids=src))
    invoked = tuple(f for f in dict.fromkeys(summary.facts_invoked) if f in fa)
    if dropped:
        logger.info("summary validation dropped %d candidate(s) without in-act evidence", dropped)
    return replace(
        summary, achievement=achievements, deviations=deviations, candidates=tuple(candidates), facts_invoked=invoked
    )


def empty_summary() -> Summary:
    return Summary(achievement=(), deviations=(), candidates=(), facts_invoked=())


__all__ = [
    "Achievement",
    "Deviation",
    "axis_values",
    "default_plan",
    "empty_summary",
    "looks_like_dialogue",
    "open_with_narration",
    "validate_summary",
]
