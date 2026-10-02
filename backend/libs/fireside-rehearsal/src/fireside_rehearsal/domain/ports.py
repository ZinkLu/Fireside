"""rehearsal 端口（07-rehearsal.md §3）。Agent 端口是无状态服务：输入全部来自本回合（INV-2）。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from fireside_kernel.uow import UnitOfWork

from fireside_rehearsal.domain.model import Direction, Summary


@dataclass(frozen=True, kw_only=True)
class SeatInfo:
    seat_id: str
    entity_id: str | None
    name: str
    persona: str = ""
    occupant_kind: str = "agent"


@dataclass(frozen=True, kw_only=True)
class StateDigest:
    """驱动席侧的全知摘要（作者视图，不受 INV-1 约束；零模型调用）。"""

    effective_facts: list[str] = field(default_factory=list)
    recent_summaries: list[dict[str, Any]] = field(default_factory=list)
    current_act_events: list[str] = field(default_factory=list)
    cast: list[SeatInfo] = field(default_factory=list)
    scene: str = ""
    entity_index: list[str] = field(default_factory=list)  # "名字(ent_id)"

    def as_text(self) -> str:
        parts = []
        if self.scene:
            parts.append("场次：" + self.scene)
        if self.cast:
            parts.append("在场：" + "、".join(f"{c.name}（{c.persona}）" if c.persona else c.name for c in self.cast))
        if self.effective_facts:
            parts.append("此刻作数的设定：\n" + "\n".join(f"- {f}" for f in self.effective_facts))
        if self.recent_summaries:
            lines = []
            for s in self.recent_summaries:
                ach = "；".join(a.get("goal", "") + "：" + a.get("status", "") for a in s.get("achievement", []))
                lines.append(f"- 第{s.get('depth')}幕：{ach}")
            parts.append("前几幕：\n" + "\n".join(lines))
        if self.current_act_events:
            parts.append("本幕到目前为止：\n" + "\n".join(self.current_act_events))
        return "\n\n".join(parts)


@dataclass(frozen=True, kw_only=True)
class TurnHints:
    is_key_act: bool = False
    persona_kind: str = "character"
    player_persona: dict[str, Any] | None = None
    after_check_result: bool = False
    scope_label: str = "公开场合"
    allow_check: bool = False
    allow_private_request: bool = False
    present: list[SeatInfo] = field(default_factory=list)
    entity_index: list[str] = field(default_factory=list)


@dataclass(frozen=True, kw_only=True)
class TurnResult:
    speech: str | None = None
    action: str | None = None
    structured: dict[str, Any] | None = None
    request_sub_channel: dict[str, Any] | None = None
    check_request: dict[str, Any] | None = None


class ActorAgent(Protocol):
    def take_turn(self, ctx: Any, seat: SeatInfo, hints: TurnHints, attribution: Any) -> TurnResult: ...


class DirectorAgent(Protocol):
    def instruct(self, direction: Direction, digest: StateDigest, seat: SeatInfo, attribution: Any) -> str: ...
    def pick_next(self, digest: StateDigest, candidates: Sequence[SeatInfo], attribution: Any) -> str: ...


class NarratorAgent(Protocol):
    def narrate(self, kind: str, source_text: str, digest: StateDigest, attribution: Any) -> str: ...


class SummaryAgent(Protocol):
    def summarize(
        self,
        direction: Direction | None,
        events: Sequence[Any],
        facts: Sequence[Any],
        digest: StateDigest,
        attribution: Any,
    ) -> Summary: ...


class DirectionAssistant(Protocol):
    def suggest(
        self, axis: str, values: Sequence[str], digest: StateDigest, attribution: Any
    ) -> list[dict[str, str]]: ...


class DriverAgent(Protocol):
    def propose_direction(self, kind: str, digest: StateDigest, attribution: Any) -> Direction: ...


class RehearsalUow(UnitOfWork, Protocol):
    act_records: Any
    runs: Any
    advance_tasks: Any
    acts: Any
    branches: Any
    channels: Any
    seats: Any
    events: Any
    entities: Any
