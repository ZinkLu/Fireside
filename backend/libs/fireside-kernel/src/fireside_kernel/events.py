"""进程内领域事件（05-cross-cutting.md §4，10-backend/01-kernel.md §4.4）。

事件只携带 id 与少量快照字段，不携带实体对象；订阅者按需重查。
派发时机由 UoW 决定：事务内 ``collect`` → COMMIT 成功 → ``bus.publish``；回滚则丢弃。
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, ClassVar, Protocol, TypeVar

from fireside_kernel.ids import (
    ActId,
    BindingId,
    BranchId,
    CandidateId,
    ChannelId,
    ConflictId,
    EntityId,
    EventId,
    ExportId,
    FactId,
    GenerationId,
    ImportId,
    MediaAssetId,
    ReminderId,
    RunId,
    SeatId,
    SubChannelId,
    TerminationId,
    WorldId,
    new_id,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class DomainEvent:
    name: ClassVar[str] = "domain.event"
    event_id: str = field(default_factory=lambda: new_id("dev"))
    occurred_at: datetime | None = None


E = TypeVar("E", bound=DomainEvent)
Unsubscribe = Callable[[], None]


# ---------------------------------------------------------------- timeline
@dataclass(frozen=True, kw_only=True)
class ChannelCreated(DomainEvent):
    name: ClassVar[str] = "channel.created"
    channel_id: ChannelId
    world_id: WorldId


@dataclass(frozen=True, kw_only=True)
class ActOpened(DomainEvent):
    name: ClassVar[str] = "act.opened"
    channel_id: ChannelId
    branch_id: BranchId
    act_id: ActId
    reason: str = "rehearsal"  # rehearsal | tidy


@dataclass(frozen=True, kw_only=True)
class ActCommitted(DomainEvent):
    name: ClassVar[str] = "act.committed"
    channel_id: ChannelId
    branch_id: BranchId
    act_id: ActId


@dataclass(frozen=True, kw_only=True)
class ActDiscarded(DomainEvent):
    name: ClassVar[str] = "act.discarded"
    channel_id: ChannelId
    branch_id: BranchId
    act_id: ActId


@dataclass(frozen=True, kw_only=True)
class BranchCreated(DomainEvent):
    name: ClassVar[str] = "branch.created"
    channel_id: ChannelId
    branch_id: BranchId
    forked_from_act_id: ActId | None = None


@dataclass(frozen=True, kw_only=True)
class BranchUpdated(DomainEvent):
    name: ClassVar[str] = "branch.updated"
    channel_id: ChannelId
    branch_id: BranchId


@dataclass(frozen=True, kw_only=True)
class CanonChanged(DomainEvent):
    name: ClassVar[str] = "canon.changed"
    channel_id: ChannelId
    branch_id: BranchId


# ---------------------------------------------------------------- rehearsal
@dataclass(frozen=True, kw_only=True)
class RunStarted(DomainEvent):
    name: ClassVar[str] = "run.started"
    channel_id: ChannelId
    branch_id: BranchId
    act_id: ActId
    run_id: RunId


@dataclass(frozen=True, kw_only=True)
class RunProgressed(DomainEvent):
    name: ClassVar[str] = "run.progress"
    channel_id: ChannelId
    branch_id: BranchId
    act_id: ActId
    run_id: RunId
    phase_index: int
    phase_scope: str
    round: int
    seat_id: SeatId | None


@dataclass(frozen=True, kw_only=True)
class RunAwaitingHuman(DomainEvent):
    name: ClassVar[str] = "run.awaiting_human"
    channel_id: ChannelId
    branch_id: BranchId
    act_id: ActId
    run_id: RunId
    seat_id: SeatId


@dataclass(frozen=True, kw_only=True)
class RunSucceeded(DomainEvent):
    name: ClassVar[str] = "run.succeeded"
    channel_id: ChannelId
    branch_id: BranchId
    act_id: ActId
    run_id: RunId


@dataclass(frozen=True, kw_only=True)
class RunFailed(DomainEvent):
    name: ClassVar[str] = "run.failed"
    channel_id: ChannelId
    branch_id: BranchId
    act_id: ActId
    run_id: RunId
    error_code: str
    stage: str = "perform"


@dataclass(frozen=True, kw_only=True)
class RunCancelled(DomainEvent):
    name: ClassVar[str] = "run.cancelled"
    channel_id: ChannelId
    branch_id: BranchId
    act_id: ActId
    run_id: RunId


@dataclass(frozen=True, kw_only=True)
class SummaryReady(DomainEvent):
    name: ClassVar[str] = "summary.ready"
    channel_id: ChannelId
    act_id: ActId


# ---------------------------------------------------------------- channel
@dataclass(frozen=True, kw_only=True)
class EventAppended(DomainEvent):
    name: ClassVar[str] = "event.appended"
    channel_id: ChannelId
    act_id: ActId
    event_id: EventId
    sub_channel_id: SubChannelId | None
    audience_seat_ids: tuple[SeatId, ...]
    run_id: RunId | None = None
    kind: str = ""  # 记录类型（narration / speech / …）：订阅者据此先行过滤，免读库


@dataclass(frozen=True, kw_only=True)
class SubChannelOpened(DomainEvent):
    name: ClassVar[str] = "subchannel.opened"
    channel_id: ChannelId
    act_id: ActId
    sub_channel_id: SubChannelId
    member_seat_ids: tuple[SeatId, ...]


@dataclass(frozen=True, kw_only=True)
class SubChannelClosed(DomainEvent):
    name: ClassVar[str] = "subchannel.closed"
    channel_id: ChannelId
    act_id: ActId
    sub_channel_id: SubChannelId
    member_seat_ids: tuple[SeatId, ...]
    summary_event_id: EventId | None = None
    summary_audience_seat_ids: tuple[SeatId, ...] = ()


@dataclass(frozen=True, kw_only=True)
class SeatChanged(DomainEvent):
    name: ClassVar[str] = "seat.changed"
    channel_id: ChannelId
    seat_id: SeatId


# ---------------------------------------------------------------- curation / world
@dataclass(frozen=True, kw_only=True)
class CandidateDecided(DomainEvent):
    name: ClassVar[str] = "candidate.decided"
    channel_id: ChannelId
    act_id: ActId
    candidate_id: CandidateId
    status: str


@dataclass(frozen=True, kw_only=True)
class ConflictResolved(DomainEvent):
    name: ClassVar[str] = "conflict.resolved"
    channel_id: ChannelId
    act_id: ActId
    conflict_id: ConflictId
    choice: str


@dataclass(frozen=True, kw_only=True)
class FactCreated(DomainEvent):
    name: ClassVar[str] = "fact.created"
    world_id: WorldId
    fact_id: FactId
    layer: str
    channel_id: ChannelId | None
    knowledge_scope: str
    known_by: tuple[EntityId, ...] = ()


@dataclass(frozen=True, kw_only=True)
class FactTerminated(DomainEvent):
    name: ClassVar[str] = "fact.terminated"
    world_id: WorldId
    fact_id: FactId
    termination_id: TerminationId
    channel_id: ChannelId | None
    knowledge_scope: str
    known_by: tuple[EntityId, ...] = ()


# ---------------------------------------------------------------- insight
@dataclass(frozen=True, kw_only=True)
class ReminderRaised(DomainEvent):
    name: ClassVar[str] = "reminder.raised"
    channel_id: ChannelId
    act_id: ActId
    reminder_id: ReminderId


# ---------------------------------------------------------------- llm / mediagen
@dataclass(frozen=True, kw_only=True)
class UsageRecorded(DomainEvent):
    name: ClassVar[str] = "usage.updated"
    cost_usd_micros: int
    modality: str = "text"
    world_id: WorldId | None = None
    channel_id: ChannelId | None = None
    branch_id: BranchId | None = None
    act_id: ActId | None = None
    run_id: RunId | None = None
    job_id: str | None = None


# ---------------------------------------------------------------- export / import
@dataclass(frozen=True, kw_only=True)
class ExportReady(DomainEvent):
    name: ClassVar[str] = "export.ready"
    export_id: ExportId
    kind: str
    status: str = "ready"
    world_id: WorldId | None = None
    channel_id: ChannelId | None = None


@dataclass(frozen=True, kw_only=True)
class ImportProgressed(DomainEvent):
    name: ClassVar[str] = "import.progress"
    import_id: ImportId
    world_id: WorldId | None
    done: int
    total: int
    stage: str


# ---------------------------------------------------------------- media（世界级）
@dataclass(frozen=True, kw_only=True)
class MediaAssetCreated(DomainEvent):
    name: ClassVar[str] = "media.created"
    world_id: WorldId | None
    asset_id: MediaAssetId


@dataclass(frozen=True, kw_only=True)
class MediaAssetUpdated(DomainEvent):
    name: ClassVar[str] = "media.updated"
    world_id: WorldId | None
    asset_id: MediaAssetId


@dataclass(frozen=True, kw_only=True)
class MediaAssetArchived(DomainEvent):
    name: ClassVar[str] = "media.archived"
    world_id: WorldId | None
    asset_id: MediaAssetId


@dataclass(frozen=True, kw_only=True)
class MediaBindingChanged(DomainEvent):
    name: ClassVar[str] = "binding.changed"
    world_id: WorldId
    target_kind: str
    target_id: str
    slot: str
    old_binding_id: BindingId | None = None
    new_binding_id: BindingId | None = None
    old_knowledge_scope: str | None = None
    old_known_by: tuple[EntityId, ...] = ()
    new_knowledge_scope: str | None = None
    new_known_by: tuple[EntityId, ...] = ()


@dataclass(frozen=True, kw_only=True)
class GenerationProgressed(DomainEvent):
    name: ClassVar[str] = "generation.progress"
    world_id: WorldId
    job_id: GenerationId
    status: str
    stage: str
    done: int = 0
    total: int = 0


@dataclass(frozen=True, kw_only=True)
class GenerationSucceeded(DomainEvent):
    name: ClassVar[str] = "generation.succeeded"
    world_id: WorldId
    job_id: GenerationId


@dataclass(frozen=True, kw_only=True)
class GenerationFailed(DomainEvent):
    name: ClassVar[str] = "generation.failed"
    world_id: WorldId
    job_id: GenerationId
    error_code: str


@dataclass(frozen=True, kw_only=True)
class GenerationCancelled(DomainEvent):
    name: ClassVar[str] = "generation.cancelled"
    world_id: WorldId
    job_id: GenerationId


@dataclass(frozen=True, kw_only=True)
class VoiceLinesChanged(DomainEvent):
    """稿纸配音的状态变了（排队、开始、完成、失败、撤下）；只带记录 id，客户端据此重取配音列表。"""

    name: ClassVar[str] = "voice.changed"
    channel_id: ChannelId
    event_ids: tuple[EventId, ...]


# ---------------------------------------------------------------- 收集与总线
class EventCollector(Protocol):
    def collect(self, event: DomainEvent) -> None: ...


class EventBus(Protocol):
    def subscribe(self, event_type: type[E], handler: Callable[[E], None]) -> Unsubscribe: ...

    def publish(self, events: Sequence[DomainEvent]) -> None: ...


class BufferedCollector:
    """UoW 内收集事件；提交后 ``drain`` 交给总线，回滚则 ``clear``。"""

    def __init__(self) -> None:
        self._items: list[DomainEvent] = []

    def collect(self, event: DomainEvent) -> None:
        self._items.append(event)

    def drain(self) -> list[DomainEvent]:
        items = self._items
        self._items = []
        return items

    def clear(self) -> None:
        self._items.clear()

    def __len__(self) -> int:
        return len(self._items)


class InProcessEventBus:
    """同步、进程内、按类型订阅（``DomainEvent`` 订阅全部）。订阅者异常只记日志，不向发布者传播。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._handlers: dict[type, list[Callable[[Any], None]]] = {}

    def subscribe(self, event_type: type[E], handler: Callable[[E], None]) -> Unsubscribe:
        with self._lock:
            self._handlers.setdefault(event_type, []).append(handler)
        logger.debug("event bus subscribe type=%s handler=%r", event_type.__name__, handler)

        def _unsubscribe() -> None:
            with self._lock:
                lst = self._handlers.get(event_type, [])
                if handler in lst:
                    lst.remove(handler)

        return _unsubscribe

    def publish(self, events: Sequence[DomainEvent]) -> None:
        for event in events:
            with self._lock:
                handlers = [h for t, hs in self._handlers.items() if isinstance(event, t) for h in hs]
            logger.debug("event bus publish name=%s handlers=%d", event.name, len(handlers))
            for handler in handlers:
                try:
                    handler(event)
                except Exception:  # noqa: BLE001 - 订阅者异常不得回滚已提交事务
                    logger.exception("event subscriber failed event=%s handler=%r", event.name, handler)
