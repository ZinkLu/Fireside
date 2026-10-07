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
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, NamedTuple

from fireside_kernel.events import DomainEvent
from fireside_kernel.ids import EntityId, EventId, SeatId, new_id

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------ 可见性规则
@dataclass(frozen=True)
class Visibility:
    kind: str  # everyone | author_only | audience | seat_or_author | members_or_author | knowledge
    seats: frozenset[str] = frozenset()
    scope: str | None = None
    known_by: frozenset[EntityId] = frozenset()


EVERYONE = Visibility("everyone")
AUTHOR_ONLY = Visibility("author_only")


@dataclass(frozen=True)
class Viewer:
    is_author: bool = True
    seat_id: SeatId | None = None
    entity_id: EntityId | None = None


Topic = tuple[str, str]  # ("channel", id) | ("world", id)
#: 按观看者裁剪帧内容（例如席位看不到推演计划）；None = 原样下发。
Reducer = Callable[[dict[str, Any], Viewer], dict[str, Any] | None]


class FrameSpec(NamedTuple):
    """一条待发的 SSE 帧：发到哪个话题、事件名、data、谁看得见、按观看者裁剪。"""

    topic: Topic
    name: str
    data: dict[str, Any]
    vis: Visibility
    reducer: Reducer | None = None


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
        self.mapper: Callable[[DomainEvent], Awaitable[list[FrameSpec]]] | None = None
        self._inbox: asyncio.Queue[DomainEvent | None] | None = None
        self._worker: asyncio.Task[None] | None = None
        self.boot_id = new_id("sse")

    # -------------------------------------------------------------- 发布
    def on_domain_event(self, evt: DomainEvent) -> None:
        """总线回调（同步，事务提交后调用）：只入队；映射要查库，由单个工作任务按序处理，保证帧的顺序。"""
        if self.mapper is None or self._inbox is None:
            return
        self._inbox.put_nowait(evt)

    async def start(self) -> None:
        """在事件循环里启动映射工作任务（应用启动时调用）。"""
        if self._worker is not None:
            return
        self._inbox = asyncio.Queue()
        self._worker = asyncio.get_running_loop().create_task(self._run(), name="fireside-sse-mapper")

    async def stop(self) -> None:
        if self._inbox is not None and self._worker is not None:
            self._inbox.put_nowait(None)
            await self._worker
        self._worker = None
        self._inbox = None

    async def drain(self) -> None:
        """等已入队的领域事件都映射并发出（测试用）。"""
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
                    self.emit(f.topic, f.name, f.data, f.vis, f.reducer)
            except Exception:  # noqa: BLE001 - 广播失败不得影响已提交事务
                logger.exception("sse mapping failed for event %s", getattr(evt, "name", evt))
            finally:
                inbox.task_done()

    def emit(
        self,
        topic: Topic,
        name: str,
        data: dict[str, Any],
        vis: Visibility,
        reducer: Reducer | None = None,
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
        self, topic: tuple[str, str], view: Viewer, last_event_id: EventId | None = None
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
