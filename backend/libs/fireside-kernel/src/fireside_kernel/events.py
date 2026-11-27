"""Domain events published after transaction commit, and their collection and delivery."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any, ClassVar, Protocol, TypeVar, override

from pydantic import BaseModel, ConfigDict, Field

from fireside_kernel.ids import new_id

logger = logging.getLogger(__name__)


class DomainEvent(BaseModel):
    """An immutable fact, published to subscribers after the transaction that produced it commits."""

    if TYPE_CHECKING:
        # Type-check construction against the exact field types; validate in Pydantic's lax mode at runtime.
        model_config = ConfigDict(frozen=True, strict=True)
    else:
        model_config = ConfigDict(frozen=True)

    name: ClassVar[str] = "domain.event"
    event_id: str = Field(default_factory=lambda: new_id("dev"))
    occurred_at: datetime | None = None

    @override
    def __str__(self) -> str:
        return repr(self)


E = TypeVar("E", bound=DomainEvent)
Unsubscribe = Callable[[], None]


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
