"""rehearsal 实体（03-domain-model.md §6，07-rehearsal.md §2）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal

from fireside_kernel.ids import (
    ActId,
    BranchId,
    CandidateId,
    ChannelId,
    EventId,
    FactId,
    RunId,
    SeatId,
    SubChannelId,
    TaskId,
)
from fireside_kernel.triple import Triple

if TYPE_CHECKING:
    from _typeshed import DataclassInstance

Granularity = Literal["intent", "scene"]
Axis = Literal["information", "agency", "life", "outcome", "cost", "none"]
RunStatus = Literal["queued", "running", "awaiting_human", "succeeded", "failed", "cancelled"]
ActRecordKind = Literal["rehearsal", "tidy"]
AdvanceStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]
ACTIVE_RUN_STATUSES: frozenset[str] = frozenset({"queued", "running", "awaiting_human"})
TERMINAL_RUN_STATUSES: frozenset[str] = frozenset({"succeeded", "failed", "cancelled"})

AXIS_VALUES: dict[str, tuple[str, ...]] = {
    "information": ("说了", "没说", "说了一半", "说了假的"),
    "agency": ("甲主导", "乙主导", "第三方插入"),
    "life": ("杀", "不杀"),
    "outcome": ("达成", "失败", "惨胜"),
    "cost": (),  # 取值为在场实体（≥ 2）
}


@dataclass(frozen=True, kw_only=True)
class Placeholder:
    function: str
    target: str | None = None


@dataclass(frozen=True, kw_only=True)
class Direction:
    text: str
    granularity: Granularity = "intent"
    kind: Literal["destination", "obstacle"] = "destination"
    placeholders: tuple[Placeholder, ...] = ()
    axis: Axis | None = None
    looks_like_dialogue: bool = False
    hints: tuple[str, ...] = ()  # "这幕用它"附上的提醒文本（作者侧）


@dataclass(frozen=True, kw_only=True)
class PlanOptions:
    director_every_round: bool = False
    direct_human_seats: bool = False
    open_with_narration: bool | None = None
    resolve_after_check: bool = True


@dataclass(frozen=True, kw_only=True)
class Phase:
    scope: Literal["main"] | SubChannelId = "main"  # main | sub_channel_id
    rounds: int = 2
    seat_order: tuple[SeatId, ...] = ()


@dataclass(frozen=True, kw_only=True)
class ActPlan:
    phases: tuple[Phase, ...] = ()
    turn_policy: Literal["round_robin", "director_picks"] = "round_robin"
    pause_each_round: bool = False
    rounds_default: int = 2
    options: PlanOptions = field(default_factory=PlanOptions)


@dataclass(frozen=True, kw_only=True)
class Usage:
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd_micros: int = 0

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            calls=self.calls + other.calls,
            tokens_in=self.tokens_in + other.tokens_in,
            tokens_out=self.tokens_out + other.tokens_out,
            cost_usd_micros=self.cost_usd_micros + other.cost_usd_micros,
        )


@dataclass(frozen=True, kw_only=True)
class Achievement:
    goal: str
    status: Literal["achieved", "partial", "missed"]
    evidence_event_ids: tuple[EventId, ...] = ()


@dataclass(frozen=True, kw_only=True)
class Deviation:
    kind: Literal["within_direction", "outside_direction"]
    text: str
    evidence_event_ids: tuple[EventId, ...] = ()
    disposition: Literal["keep_as_thread", "redo"] | None = None


@dataclass(frozen=True, kw_only=True)
class CandidateSketch:
    """总结里的候选快照（完整候选在 curation 的 fact_candidates 表）。"""

    candidate_id: CandidateId | None = None
    statement: str
    structured: Triple | None = None
    gate1_reason: str = ""
    source_event_ids: tuple[EventId, ...] = ()


@dataclass(frozen=True, kw_only=True)
class Summary:
    achievement: tuple[Achievement, ...] = ()
    deviations: tuple[Deviation, ...] = ()
    candidates: tuple[CandidateSketch, ...] = ()
    facts_invoked: tuple[FactId, ...] = ()
    model: str | None = None
    usage: Usage = field(default_factory=Usage)


@dataclass(frozen=True, kw_only=True)
class ActRecord:
    act_id: ActId
    kind: ActRecordKind = "rehearsal"
    direction: Direction | None = None
    present_seat_ids: tuple[SeatId, ...] = ()
    plan: ActPlan | None = None
    summary: Summary | None = None
    usage: Usage = field(default_factory=Usage)
    is_key_act: bool = False


@dataclass(frozen=True, kw_only=True)
class RunCursor:
    phase_index: int = 0
    round: int = 0
    seat_id: SeatId | None = None


@dataclass(frozen=True, kw_only=True)
class Awaiting:
    seat_id: SeatId
    since: datetime
    options: tuple[str, ...] = ("skip", "let_agent")
    round_boundary: bool = False


@dataclass(frozen=True, kw_only=True)
class RunError:
    code: str
    message: str = ""
    stage: Literal["perform", "summary"] = "perform"


@dataclass(frozen=True, kw_only=True)
class Run:
    id: RunId
    act_id: ActId
    channel_id: ChannelId
    branch_id: BranchId
    status: RunStatus = "queued"
    plan: ActPlan = field(default_factory=ActPlan)
    cursor: RunCursor | None = None
    awaiting: Awaiting | None = None
    first_seq: int | None = None
    last_seq: int | None = None
    usage: Usage = field(default_factory=Usage)
    error: RunError | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    created_at: datetime


@dataclass(frozen=True, kw_only=True)
class AdvanceTask:
    id: TaskId
    branch_id: BranchId
    channel_id: ChannelId
    status: AdvanceStatus = "queued"
    acts_requested: int = 1
    acts_done: int = 0
    done_act_ids: tuple[ActId, ...] = ()
    run_ids: tuple[RunId, ...] = ()  # 成败都保留；预算按这些 run 与任务归因账本重算
    auto_commit: bool = True
    budget_usd_micros: int | None = None
    spent_usd_micros: int = 0
    current_act_id: ActId | None = None
    error: RunError | None = None
    created_at: datetime
    updated_at: datetime


def to_plain(obj: DataclassInstance) -> dict[str, Any]:  # pragma: no cover - 调试辅助
    from dataclasses import asdict

    return asdict(obj)


@dataclass(frozen=True, kw_only=True)
class DirectionSuggestion:
    """方向建议（D-026）：沿某个分歧轴的一个取值写一条方向。"""

    axis_value: str
    text: str
