"""SSE 广播器（15-server.md §4.7，30-contracts/02-sse-events.md）。

- 订阅总线：UoW 提交后（可能在任务线程里）收到领域事件 → 映射成 0..n 帧 → 写入 topic 的环形缓冲 → 推给订阅者。
- 可见性只在 ``filters.allows`` 一处判定（INV-1 在推送侧的唯一判定点）。
- 订阅者是 asyncio 队列；跨线程推送用 ``loop.call_soon_threadsafe``。
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from collections import deque
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from fireside_kernel.events import DomainEvent
from fireside_kernel.ids import new_id

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------ 可见性规则
@dataclass(frozen=True)
class Visibility:
    kind: str  # everyone | author_only | audience | seat_or_author | members_or_author | knowledge
    seats: frozenset[str] = frozenset()
    scope: str | None = None
    known_by: frozenset[str] = frozenset()


EVERYONE = Visibility("everyone")
AUTHOR_ONLY = Visibility("author_only")


@dataclass(frozen=True)
class Viewer:
    is_author: bool = True
    seat_id: str | None = None
    entity_id: str | None = None


def allows(rule: Visibility, view: Viewer) -> bool:
    if rule.kind == "everyone":
        return True
    if view.is_author:
        return True
    if rule.kind == "author_only":
        return False
    if rule.kind in ("audience", "members_or_author"):
        return view.seat_id in rule.seats
    if rule.kind == "seat_or_author":
        return view.seat_id in rule.seats
    if rule.kind == "knowledge":
        return rule.scope == "common" or (view.entity_id is not None and view.entity_id in rule.known_by)
    return False


@dataclass
class Frame:
    id: str
    topic: tuple[str, str]
    name: str
    data: dict[str, Any]
    visibility: Visibility
    ts: float = field(default_factory=time.time)
    reducer: Callable[[dict[str, Any], Viewer], dict[str, Any] | None] | None = None

    def render(self, view: Viewer) -> bytes | None:
        data = self.data
        if self.reducer is not None:
            data = self.reducer(data, view)
            if data is None:
                return None
        body = json.dumps(data, ensure_ascii=False, default=str)
        return f"id: {self.id}\nevent: {self.name}\ndata: {body}\n\n".encode()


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


@dataclass(eq=False)
class _Sub:
    topic: tuple[str, str]
    view: Viewer
    queue: asyncio.Queue[Frame | None]
    loop: asyncio.AbstractEventLoop


class Broadcaster:
    """``mapper(evt) -> list[Frame-spec]`` 由 server 提供（需要查库补全 payload）。"""

    def __init__(
        self,
        *,
        ring_size: int = 500,
        ring_ttl_s: float = 600,
        heartbeat_s: float = 20,
        queue_max: int = 256,
        coalesce_s: float = 1.0,
    ) -> None:
        self.ring_size, self.ring_ttl, self.heartbeat_s, self.queue_max = ring_size, ring_ttl_s, heartbeat_s, queue_max
        self.coalesce_s = coalesce_s
        self._lock = threading.Lock()
        self._rings: dict[tuple[str, str], _Ring] = {}
        self._subs: dict[tuple[str, str], set[_Sub]] = {}
        self._last_emit: dict[tuple[tuple[str, str], str], float] = {}
        self.mapper: (
            Callable[[DomainEvent], list[tuple[tuple[str, str], str, dict[str, Any], Visibility, Any]]] | None
        ) = None
        self.boot_id = new_id("sse")

    # -------------------------------------------------------------- 发布
    def on_domain_event(self, evt: DomainEvent) -> None:
        if self.mapper is None:
            return
        try:
            specs = self.mapper(evt)
        except Exception:  # noqa: BLE001 - 广播失败不得影响已提交事务
            logger.exception("sse mapping failed for event %s", evt.name)
            return
        for topic, name, data, vis, reducer in specs:
            self.emit(topic, name, data, vis, reducer)

    def emit(
        self,
        topic: tuple[str, str],
        name: str,
        data: dict[str, Any],
        vis: Visibility,
        reducer: Any = None,
        *,
        coalesce: bool = False,
    ) -> None:
        if coalesce:
            key = (topic, name)
            now = time.time()
            if now - self._last_emit.get(key, 0) < self.coalesce_s:
                return
            self._last_emit[key] = now
        frame = Frame(id=new_id("sse"), topic=topic, name=name, data=data, visibility=vis, reducer=reducer)
        with self._lock:
            self._rings.setdefault(topic, _Ring(self.ring_size, self.ring_ttl)).append(frame)
            subs = list(self._subs.get(topic, ()))
        delivered = 0
        for sub in subs:
            if allows(vis, sub.view):
                self._put(sub, frame)
                delivered += 1
        logger.debug("sse emit topic=%s name=%s delivered=%d", topic, name, delivered)

    def _put(self, sub: _Sub, frame: Frame | None) -> None:
        def _do() -> None:
            if sub.queue.full():
                logger.info("sse subscriber queue full; closing connection topic=%s", sub.topic)
                while not sub.queue.empty():
                    sub.queue.get_nowait()
                sub.queue.put_nowait(None)
                return
            sub.queue.put_nowait(frame)

        try:
            sub.loop.call_soon_threadsafe(_do)
        except RuntimeError:  # 事件循环已关闭
            pass

    # -------------------------------------------------------------- 订阅
    async def subscribe(
        self, topic: tuple[str, str], view: Viewer, last_event_id: str | None = None
    ) -> AsyncIterator[bytes]:
        loop = asyncio.get_running_loop()
        sub = _Sub(topic=topic, view=view, queue=asyncio.Queue(maxsize=self.queue_max), loop=loop)
        with self._lock:
            self._subs.setdefault(topic, set()).add(sub)
            ring = self._rings.get(topic)
            backlog = ring.after(last_event_id) if (ring and last_event_id) else None
        logger.info(
            "sse subscribe topic=%s author=%s seat=%s last_id=%s", topic, view.is_author, view.seat_id, last_event_id
        )
        try:
            if last_event_id:
                if backlog is None:
                    reason = "evicted" if (ring and ring.frames) else "restarted"
                    yield self._resync(topic, reason)
                else:
                    for f in backlog:
                        if allows(f.visibility, view):
                            out = f.render(view)
                            if out:
                                yield out
            yield b": connected\n\n"
            while True:
                try:
                    frame = await asyncio.wait_for(sub.queue.get(), timeout=self.heartbeat_s)
                except TimeoutError:
                    yield self._heartbeat(topic)
                    continue
                if frame is None:
                    break
                out = frame.render(view)
                if out:
                    yield out
        finally:
            with self._lock:
                self._subs.get(topic, set()).discard(sub)
            logger.info("sse unsubscribe topic=%s", topic)

    def _envelope(self, topic: tuple[str, str], payload: dict[str, Any]) -> dict[str, Any]:
        key = "channel_id" if topic[0] == "channel" else "world_id"
        return {"ts": datetime.now(UTC).isoformat().replace("+00:00", "Z"), key: topic[1], "payload": payload}

    def _heartbeat(self, topic: tuple[str, str]) -> bytes:
        return f"event: heartbeat\ndata: {json.dumps(self._envelope(topic, {}))}\n\n".encode()

    def _resync(self, topic: tuple[str, str], reason: str) -> bytes:
        body = json.dumps(self._envelope(topic, {"reason": reason}))
        return f"id: {new_id('sse')}\nevent: stream.resync\ndata: {body}\n\n".encode()

    def subscriber_count(self, topic: tuple[str, str]) -> int:
        with self._lock:
            return len(self._subs.get(topic, ()))
