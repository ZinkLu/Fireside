"""rehearsal 端口（07-rehearsal.md §3）。Agent 端口是无状态服务：输入全部来自本回合（INV-2）。

``SeatInfo`` / ``StateDigest`` / ``TurnHints`` 定义在 ``fireside_agents.contracts``（实例层也要用），这里再导出。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol, override

from fireside_agents.contracts import SeatInfo, StateDigest, TurnDraft, TurnHints
from fireside_channel.domain.model import Event
from fireside_channel.domain.ports import ChannelRepos, EventRepository
from fireside_insight.domain.reminder import Reminder, ReminderTiming
from fireside_kernel.ids import ActId, BranchId, ChannelId, RunId, SeatId, SubChannelId, TaskId
from fireside_llm import CallContext, UsageAggregate, UsageQuery
from fireside_timeline.domain.ports import TimelineRepos
from fireside_world.domain.model import Fact
from fireside_world.domain.ports import EntityRepository

from fireside_rehearsal.domain.model import ActRecord, AdvanceTask, Direction, DirectionSuggestion, Run, Summary

if TYPE_CHECKING:
    from fireside_memory import HydratedContext


@dataclass(frozen=True, kw_only=True)
class TurnResult:
    speech: str | None = None
    action: str | None = None
    # 以下三项是模型受限输出的 JSON 形状（三元组 / 私下场次申请 / 检定申请），开放结构
    structured: dict[str, Any] | None = None
    request_sub_channel: dict[str, Any] | None = None
    check_request: dict[str, Any] | None = None
    inner_monologues: tuple[str, ...] = ()  # 本回合的内心独白（落成受众仅本席位的事件，20-agents.md §5）


class ActorAgent(Protocol):
    async def take_turn(
        self, ctx: HydratedContext, seat: SeatInfo, hints: TurnHints, attribution: CallContext
    ) -> TurnResult: ...


@dataclass(frozen=True, kw_only=True)
class LiveTurn:
    """一个进行中的演员回合。受众按这一回合将要落下的台词计算（与落库后的事件相同，INV-1）。"""

    turn_id: str  # 回合标识：同一 run 里每回合不同；客户端据此替换同一回合的草稿
    channel_id: ChannelId
    act_id: ActId
    run_id: RunId
    seat_id: SeatId
    sub_channel_id: SubChannelId | None
    audience_seat_ids: tuple[SeatId, ...]


class TurnDraftSink(Protocol):
    """回合进行中的累计台词与动作（07-rehearsal.md §4.3）：组合根绑到实时推送。

    只供显示——不落库、不进续传缓冲、不进任何角色的上下文。两个方法都在事件循环线程上同步调用，不得阻塞。
    """

    def update(self, turn: LiveTurn, draft: TurnDraft) -> None: ...

    def end(self, turn: LiveTurn) -> None:
        """模型这一回合已经返回（成败都调，在写事务之前）：压着的最后一段立即发出，此后这一回合不再有草稿。"""
        ...


class DirectorAgent(Protocol):
    async def instruct(
        self, direction: Direction, digest: StateDigest, seat: SeatInfo, attribution: CallContext
    ) -> str: ...
    async def pick_next(
        self, digest: StateDigest, candidates: Sequence[SeatInfo], attribution: CallContext
    ) -> SeatId: ...


class NarratorAgent(Protocol):
    async def narrate(self, kind: str, source_text: str, digest: StateDigest, attribution: CallContext) -> str: ...


class SummaryAgent(Protocol):
    async def summarize(
        self,
        direction: Direction | None,
        events: Sequence[Event],
        facts: Sequence[Fact],
        digest: StateDigest,
        attribution: CallContext,
    ) -> Summary: ...


class DirectionAssistant(Protocol):
    async def suggest(
        self, axis: str, values: Sequence[str], digest: StateDigest, attribution: CallContext
    ) -> list[DirectionSuggestion]: ...


class DriverAgent(Protocol):
    async def propose_direction(self, kind: str, digest: StateDigest, attribution: CallContext) -> Direction: ...


class PostSummaryHook(Protocol):
    """总结落库后的钩子（事后提醒）：组合根绑定；失败只记日志。"""

    async def __call__(self, act_id: ActId) -> None: ...


class ActOpenedHook(Protocol):
    """自动推进开出一幕草稿后的钩子（事前提醒）：组合根绑定。"""

    async def __call__(self, act_id: ActId) -> None: ...


class ActRecordRepository(Protocol):
    async def get(self, act_id: ActId) -> ActRecord | None: ...
    async def by_ids(self, act_ids: Sequence[ActId]) -> dict[ActId, ActRecord]: ...
    async def save(self, rec: ActRecord) -> None: ...
    async def set_key_act(self, act_id: ActId, value: bool) -> None: ...
    async def count_key_acts(self, channel_id: ChannelId) -> int: ...
    async def present_seat_ids(self, act_id: ActId) -> list[SeatId] | None: ...
    async def direction_text(self, act_id: ActId) -> str | None: ...
    async def delete(self, act_id: ActId) -> None: ...


class RunRepository(Protocol):
    async def get(self, run_id: RunId) -> Run | None: ...
    async def add(self, run: Run) -> None: ...
    async def save(self, run: Run) -> None: ...
    async def for_act(self, act_id: ActId) -> list[Run]: ...
    async def active_for_branch(self, branch_id: BranchId) -> Run | None: ...
    async def active_for_act(self, act_id: ActId) -> Run | None: ...
    async def all_active(self) -> list[Run]: ...


class AdvanceTaskRepository(Protocol):
    async def get(self, task_id: TaskId) -> AdvanceTask | None: ...
    async def add(self, t: AdvanceTask) -> None: ...
    async def save(self, t: AdvanceTask) -> None: ...
    async def active(self) -> list[AdvanceTask]: ...


class ActEventCounter(EventRepository, Protocol):
    """``EventRepository`` 加上按幕计数（前置条件"有没有内容可以重推"用）。由 ``repos.events`` 满足。"""

    async def count_for_act(self, act_id: ActId) -> int: ...


class RunUsageLedger(Protocol):
    """账本按 run 汇总（AC-REH-08：run.usage 从账本重算）。由 ``repos.usage`` 满足。"""

    async def sum_by_run(self, run_id: RunId) -> UsageAggregate | None: ...

    async def aggregate(self, query: UsageQuery) -> UsageAggregate: ...


class ActReminders(Protocol):
    """本幕的事前 / 事后提醒：redo / 弃稿时清理。由 ``repos.reminders`` 满足。"""

    async def list_for_act(self, act_id: ActId, timing: ReminderTiming | None = None) -> Sequence[Reminder]: ...
    async def delete_for_act(self, act_id: ActId, timing: ReminderTiming | None = None) -> None: ...


class RehearsalRepos(TimelineRepos, ChannelRepos, Protocol):
    @property
    def act_records(self) -> ActRecordRepository: ...
    @property
    def runs(self) -> RunRepository: ...
    @property
    def advance_tasks(self) -> AdvanceTaskRepository: ...
    @property
    def entities(self) -> EntityRepository: ...
    @property
    @override
    def events(self) -> ActEventCounter: ...
    @property
    def usage(self) -> RunUsageLedger: ...
    @property
    def reminders(self) -> ActReminders: ...


__all__ = [
    "ActEventCounter",
    "ActOpenedHook",
    "ActRecordRepository",
    "ActReminders",
    "ActorAgent",
    "AdvanceTaskRepository",
    "DirectionAssistant",
    "DirectorAgent",
    "DriverAgent",
    "LiveTurn",
    "NarratorAgent",
    "PostSummaryHook",
    "RehearsalRepos",
    "RunRepository",
    "RunUsageLedger",
    "SeatInfo",
    "StateDigest",
    "SummaryAgent",
    "TurnDraft",
    "TurnDraftSink",
    "TurnHints",
    "TurnResult",
]
