"""Deliver committed events to authorized subscribers in order."""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections import deque
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Literal, NamedTuple, Protocol

from fireside_kernel.events import DomainEvent
from fireside_kernel.ids import new_id

from fireside_models.ids import PrincipalId, SeatId
from fireside_models.play import EventVisibility
from fireside_store.orm.session import close_current_session

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Visibility:
    kind: str  # everyone | signal | owner_only | seats
    seats: frozenset[str] = frozenset()
    event: EventVisibility | None = None


EVERYONE = Visibility("everyone")
OWNER_ONLY = Visibility("owner_only")
#: The removal notification contains no game content and reaches the displaced guest.
SIGNAL = Visibility("signal")


@dataclass(frozen=True)
class Viewer:
    """Subscription identity, updated when the principal changes seats."""

    is_owner: bool = True
    seat_id: SeatId | None = None
    principal_id: PrincipalId | None = None


Topic = tuple[str, str]  # ("game", id) | ("world", id) | ("authoring", session_id)
ResyncReason = Literal["evicted", "restarted"]


class FrameSpec(NamedTuple):
    """A mapped frame with its destination and visibility rule."""

    topic: Topic
    name: str
    data: dict[str, Any]
    vis: Visibility


def allows(rule: Visibility, view: Viewer) -> bool:
    if rule.kind == "signal":
        return True
    if not view.is_owner and view.seat_id is None:
        return False  # A guest who loses their seat no longer receives content from this game.
    if rule.event is not None:
        return rule.event.visible_to(view.seat_id)
    if rule.kind == "everyone":
        return True
    if rule.kind == "owner_only":
        return view.is_owner
    return view.seat_id in rule.seats if view.seat_id else view.is_owner


@dataclass
class Frame:
    id: str
    topic: Topic
    name: str
    data: dict[str, Any]
    visibility: Visibility
    ts: float = field(default_factory=time.time)

    def render(self, view: Viewer) -> dict[str, Any] | None:
        """Apply the current viewer's visibility rule before returning the payload."""
        return self.data if allows(self.visibility, view) else None


class _Ring:
    def __init__(self, maxlen: int, ttl: float) -> None:
        self.frames: deque[Frame] = deque(maxlen=maxlen)
        self.ttl = ttl

    def append(self, f: Frame) -> None:
        self.frames.append(f)
        cutoff = time.time() - self.ttl
        while self.frames and self.frames[0].ts < cutoff:
            self.frames.popleft()

    def after(self, last_id: str) -> list[Frame] | None:
        ids = [f.id for f in self.frames]
        if last_id not in ids:
            return None
        return list(self.frames)[ids.index(last_id) + 1 :]


class FrameSink(Protocol):
    """A connection-associated destination for authorized frames."""

    loop: asyncio.AbstractEventLoop

    def push(self, sub: Subscription, frame: Frame) -> None: ...


@dataclass(eq=False)
class Subscription:
    key: str  # Client-provided subscription identifier, scoped to one connection.
    topic: Topic
    view: Viewer
    sink: FrameSink


#: Hears how many subscriptions a topic has, each time one is attached to it or detached from it.
type PresenceListener = Callable[[Topic, int], None]


@dataclass(frozen=True)
class Backlog:
    """Frames or a resync instruction for a reconnecting subscriber."""

    frames: tuple[Frame, ...] = ()
    resync: ResyncReason | None = None


class Broadcaster:
    """Map committed domain events and fan them out to subscribers."""

    def __init__(self, *, ring_size: int = 500, ring_ttl_s: float = 600, coalesce_s: float = 1.0) -> None:
        self.ring_size, self.ring_ttl, self.coalesce_s = ring_size, ring_ttl_s, coalesce_s
        self._lock = threading.Lock()
        self._rings: dict[Topic, _Ring] = {}
        self._subs: dict[Topic, set[Subscription]] = {}
        self._presence: list[PresenceListener] = []
        self._last_emit: dict[tuple[Topic, str], float] = {}
        self.mapper: Callable[[DomainEvent], Awaitable[list[FrameSpec]]] | None = None
        self._inbox: asyncio.Queue[DomainEvent | None] | None = None
        self._worker: asyncio.Task[None] | None = None
        self.boot_id = new_id("frm")  # A new process ID signals that the in-memory resumption buffer was reset.

    def on_domain_event(self, evt: DomainEvent) -> None:
        """Queue committed domain events for ordered processing."""
        if self.mapper is None or self._inbox is None:
            return
        self._inbox.put_nowait(evt)

    async def start(self) -> None:
        """Start the event mapper on the running event loop."""
        if self._worker is not None:
            return
        self._inbox = asyncio.Queue()
        self._worker = asyncio.get_running_loop().create_task(self._run(), name="fireside-frame-mapper")

    async def stop(self) -> None:
        if self._inbox is not None and self._worker is not None:
            self._inbox.put_nowait(None)
            await self._worker
        self._worker = None
        self._inbox = None

    async def drain(self) -> None:
        """Wait until all queued events have been mapped."""
        if self._inbox is not None:
            await self._inbox.join()

    async def _run(self) -> None:
        inbox = self._inbox
        if inbox is None:
            raise RuntimeError("broadcaster worker started without an inbox")
        while True:
            evt = await inbox.get()
            try:
                if evt is None:
                    return
                if self.mapper is None:
                    continue
                for f in await self.mapper(evt):
                    self.emit(f.topic, f.name, f.data, f.vis)
            except Exception:  # noqa: BLE001 - Broadcast failure cannot invalidate a committed transaction.
                logger.exception("frame mapping failed for event %s", getattr(evt, "name", evt))
            finally:
                try:
                    await close_current_session()
                finally:
                    inbox.task_done()

    def emit(
        self,
        topic: Topic,
        name: str,
        data: dict[str, Any],
        vis: Visibility,
        *,
        coalesce: bool = False,
        durable: bool = True,
    ) -> None:
        """Deliver a frame. Retain durable frames for cursor-based replay."""
        if coalesce:
            key = (topic, name)
            now = time.time()
            if now - self._last_emit.get(key, 0) < self.coalesce_s:
                return
            self._last_emit[key] = now
        frame = Frame(id=new_id("frm") if durable else "", topic=topic, name=name, data=data, visibility=vis)
        with self._lock:
            if durable:
                self._rings.setdefault(topic, _Ring(self.ring_size, self.ring_ttl)).append(frame)
            subs = list(self._subs.get(topic, ()))
        delivered = 0
        for sub in subs:
            if allows(vis, sub.view):
                self._put(sub, frame)
                delivered += 1
        logger.debug("frame emit topic=%s name=%s delivered=%d", topic, name, delivered)

    @staticmethod
    def _put(sub: Subscription, frame: Frame) -> None:
        try:
            sub.sink.loop.call_soon_threadsafe(sub.sink.push, sub, frame)
        except RuntimeError:  # The event loop has already closed.
            pass

    def attach(self, sub: Subscription, cursor: str | None) -> Backlog:
        """Capture the backlog and subscribe under one lock."""
        with self._lock:
            subs = self._subs.setdefault(sub.topic, set())
            subs.add(sub)
            watching = len(subs)
            ring = self._rings.get(sub.topic)
            missed = ring.after(cursor) if (ring and cursor) else None
        logger.info(
            "subscribe topic=%s owner=%s seat=%s cursor=%s", sub.topic, sub.view.is_owner, sub.view.seat_id, cursor
        )
        self._announce(sub.topic, watching)
        if not cursor:
            return Backlog()
        if missed is None:
            return Backlog(resync="evicted" if (ring and ring.frames) else "restarted")
        return Backlog(frames=tuple(missed))

    def detach(self, sub: Subscription) -> None:
        with self._lock:
            subs = self._subs.get(sub.topic)
            attached = subs is not None and sub in subs
            if subs is not None:
                subs.discard(sub)
                if not subs:
                    del self._subs[sub.topic]
            watching = len(subs) if subs else 0
        logger.info("unsubscribe topic=%s", sub.topic)
        if attached:
            self._announce(sub.topic, watching)

    def subscribers(self, topic: Topic) -> int:
        """How many subscriptions the topic has."""
        with self._lock:
            return len(self._subs.get(topic, ()))

    def on_presence(self, listener: PresenceListener) -> Callable[[], None]:
        """Tell `listener` how many subscriptions a topic has whenever one is attached or detached, on the event loop
        that attached or detached it. Returns the function that stops telling it."""
        self._presence.append(listener)

        def stop() -> None:
            if listener in self._presence:
                self._presence.remove(listener)

        return stop

    def _announce(self, topic: Topic, watching: int) -> None:
        for listener in tuple(self._presence):
            try:
                listener(topic, watching)
            except Exception:  # noqa: BLE001 - a listener never fails the subscription that it hears about
                logger.exception("presence listener failed topic=%s", topic)

    def reseat(self, topic: Topic, holders: Mapping[PrincipalId, SeatId]) -> None:
        """Update subscriptions when a principal's seat changes."""
        with self._lock:
            subs = tuple(self._subs.get(topic, ()))
        for sub in subs:
            principal = sub.view.principal_id
            seat = holders.get(principal) if principal is not None else None
            if seat != sub.view.seat_id:
                logger.info("subscription reseated topic=%s principal=%s seat=%s", topic, principal, seat)
                sub.view = replace(sub.view, seat_id=seat)


__all__ = [
    "EVERYONE",
    "OWNER_ONLY",
    "SIGNAL",
    "Backlog",
    "Broadcaster",
    "Frame",
    "FrameSink",
    "FrameSpec",
    "PresenceListener",
    "ResyncReason",
    "Subscription",
    "Topic",
    "Viewer",
    "Visibility",
    "allows",
]
