"""检定请求与结果（03-domain-model.md §9，12-adjudication.md §2）。

INV-8：这里没有任何能承载"难度是否合理 / 是否公平"之类结论的字段——只有算法的输入与输出。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Final, Literal

from fireside_kernel.errors import ValidationError
from fireside_kernel.ids import EntityId, EventId, SeatId

Critical = Literal["none", "success", "failure"]
Reveal = Literal["outcome_only", "margin_band", "numbers"]
REVEALS: Final[tuple[str, ...]] = ("outcome_only", "margin_band", "numbers")

DIFFICULTY_TABLE: Final[dict[str, int]] = {"easy": 10, "medium": 15, "hard": 20}
DEFAULT_DIFFICULTY_LABEL: Final[str] = "medium"
DIFFICULTY_MIN: Final[int] = 0
DIFFICULTY_MAX: Final[int] = 100


@dataclass(frozen=True, kw_only=True)
class Modifier:
    label: str
    value: int


def _validate_difficulty(d: object) -> None:
    if isinstance(d, bool):
        raise ValidationError("难度不合法", {"difficulty": d})
    if isinstance(d, int):
        if d < DIFFICULTY_MIN or d > DIFFICULTY_MAX:
            raise ValidationError("难度应在 0–100 之间", {"difficulty": d})
    elif isinstance(d, str):
        if d not in DIFFICULTY_TABLE:
            raise ValidationError("难度只能是 easy / medium / hard 或数字", {"difficulty": d})
    elif d is not None:
        raise ValidationError("难度不合法", {"difficulty": repr(d)})


@dataclass(frozen=True, kw_only=True)
class CheckRequest:
    actor_seat_id: SeatId
    skill: str
    intent: str
    difficulty: int | str | None = None
    modifiers: tuple[Modifier, ...] = ()
    target_entity_id: EntityId | None = None

    def validate(self) -> None:
        if not self.actor_seat_id:
            raise ValidationError("检定需要指明是谁")
        if not self.intent.strip():
            raise ValidationError("检定需要一句话说明要做什么")
        _validate_difficulty(self.difficulty)
        for m in self.modifiers:
            if isinstance(m.value, bool) or not isinstance(m.value, int):
                raise ValidationError("修正值必须是整数", {"label": m.label})


@dataclass(frozen=True, kw_only=True)
class Breakdown:
    engine: str
    dice: str | None = "1d20"
    skill_modifier: int = 0
    skill_known: bool = True
    modifiers: tuple[Modifier, ...] = ()
    difficulty: int | None = None
    difficulty_label: str | None = None
    difficulty_defaulted: bool = False
    critical: Critical = "none"
    note: str | None = None


@dataclass(frozen=True, kw_only=True)
class CheckResult:
    roll: int | None
    total: int | None
    success: bool
    margin: int | None
    breakdown: Breakdown = field(default_factory=lambda: Breakdown(engine="manual", dice=None))


@dataclass(frozen=True, kw_only=True)
class Adjudication:
    result: CheckResult
    process_event_id: EventId
    result_event_id: EventId
