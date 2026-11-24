"""Domain events published after transaction commit."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, ClassVar, Protocol, TypeVar

from fireside_kernel.ids import GameEventId, GameId, MediaAssetId, SeatId, WorldId, new_id

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class DomainEvent:
    name: ClassVar[str] = "domain.event"
    event_id: str = field(default_factory=lambda: new_id("dev"))
    occurred_at: datetime | None = None


E = TypeVar("E", bound=DomainEvent)
Unsubscribe = Callable[[], None]


@dataclass(frozen=True, kw_only=True)
class GameEventAppended(DomainEvent):
    """A durable game event was appended."""

    name: ClassVar[str] = "game.event"
    game_id: GameId
    game_event_id: GameEventId
    seq: int


@dataclass(frozen=True, kw_only=True)
class GameUpdated(DomainEvent):
    """Game metadata changed."""

    name: ClassVar[str] = "game.updated"
    game_id: GameId


@dataclass(frozen=True, kw_only=True)
class SeatChanged(DomainEvent):
    name: ClassVar[str] = "seat.changed"
    game_id: GameId
    seat_id: SeatId


@dataclass(frozen=True, kw_only=True)
class KnowledgeChanged(DomainEvent):
    """The knowledge visible to a seat changed."""

    name: ClassVar[str] = "knowledge.changed"
    game_id: GameId
    seat_id: SeatId


@dataclass(frozen=True, kw_only=True)
class UsageRecorded(DomainEvent):
    name: ClassVar[str] = "usage.updated"
    cost_usd_micros: int
    world_id: WorldId | None = None
    game_id: GameId | None = None
    job_id: str | None = None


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


class EventCollector(Protocol):
    def collect(self, event: DomainEvent) -> None: ...


class EventBus(Protocol):
    def subscribe(self, event_type: type[E], handler: Callable[[E], None]) -> Unsubscribe: ...

    def publish(self, events: Sequence[DomainEvent]) -> None: ...


class BufferedCollector:
    """Buffer domain events until the outer transaction commits."""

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
    """Dispatch committed events to in-process subscribers."""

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
                except Exception:  # noqa: BLE001 - A subscriber cannot roll back a committed transaction.
                    logger.exception("event subscriber failed event=%s handler=%r", event.name, handler)
