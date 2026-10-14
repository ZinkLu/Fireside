"""实时推送的广播器（15-server.md §4.7，30-contracts/02-realtime.md）。

- 订阅总线：UoW 提交后收到领域事件 → 映射成 0..n 帧 → 写入 topic 的环形缓冲 → 推给订阅者。
- 可见性只在 ``allows`` 一处判定（INV-1 在推送侧的唯一判定点）；``Frame.render`` 先判可见性再按观看者裁剪。
- 订阅者属于某条 WebSocket 连接：帧交给连接的 ``FrameSink``，由连接自己的写任务渲染后发出。
  跨线程推送用 ``loop.call_soon_threadsafe``。
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal, NamedTuple, Protocol

from fireside_kernel.events import DomainEvent
from fireside_kernel.ids import EntityId, SeatId, new_id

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


Topic = tuple[str, str]  # ("channel", id) | ("world", id) | ("authoring", session_id)
#: 按观看者裁剪帧内容（例如席位看不到推演计划）；None = 原样下发。
Reducer = Callable[[dict[str, Any], Viewer], dict[str, Any] | None]
ResyncReason = Literal["evicted", "restarted"]


class FrameSpec(NamedTuple):
    """一条待发的帧：发到哪个话题、事件名、data、谁看得见、按观看者裁剪。"""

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
    topic: Topic
    name: str
    data: dict[str, Any]
    visibility: Visibility
    ts: float = field(default_factory=time.time)
    reducer: Reducer | None = None

    def render(self, view: Viewer) -> dict[str, Any] | None:
        """这位观看者收到的 data；None = 不该收到。"""
        if not allows(self.visibility, view):
            return None
        if self.reducer is None:
            return self.data
        return self.reducer(self.data, view)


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
    """订阅者所在的连接：``push`` 总在 ``loop`` 所在线程上调用。"""

    loop: asyncio.AbstractEventLoop

    def push(self, sub: Subscription, frame: Frame) -> None: ...


@dataclass(eq=False)
class Subscription:
    key: str  # 连接内的订阅号（客户端给的 ``sub``）
    topic: Topic
    view: Viewer
    sink: FrameSink


@dataclass(frozen=True)
class Backlog:
    """登记订阅时要先补发的帧；``resync`` 非空 = 游标已不在缓冲里，客户端须重新读取。"""

    frames: tuple[Frame, ...] = ()
    resync: ResyncReason | None = None


class Broadcaster:
    """``mapper(evt) -> list[FrameSpec]`` 由 server 提供（需要查库补全 payload）。"""

    def __init__(self, *, ring_size: int = 500, ring_ttl_s: float = 600, coalesce_s: float = 1.0) -> None:
        self.ring_size, self.ring_ttl, self.coalesce_s = ring_size, ring_ttl_s, coalesce_s
        self._lock = threading.Lock()
        self._rings: dict[Topic, _Ring] = {}
        self._subs: dict[Topic, set[Subscription]] = {}
        self._last_emit: dict[tuple[Topic, str], float] = {}
        self.mapper: Callable[[DomainEvent], Awaitable[list[FrameSpec]]] | None = None
        self._inbox: asyncio.Queue[DomainEvent | None] | None = None
        self._worker: asyncio.Task[None] | None = None
        self.boot_id = new_id("frm")  # 本进程的标识：重启后变化，客户端据此知道缓冲已清空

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
        self._worker = asyncio.get_running_loop().create_task(self._run(), name="fireside-frame-mapper")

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
                logger.exception("frame mapping failed for event %s", getattr(evt, "name", evt))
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
        durable: bool = True,
    ) -> None:
        """发一帧。``durable=False`` 的帧只推给在线订阅者、不进续传缓冲、没有 id（例如助手回复的累计正文，
        断线后由快照补齐）。"""
        if coalesce:
            key = (topic, name)
            now = time.time()
            if now - self._last_emit.get(key, 0) < self.coalesce_s:
                return
            self._last_emit[key] = now
        frame = Frame(
            id=new_id("frm") if durable else "", topic=topic, name=name, data=data, visibility=vis, reducer=reducer
        )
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
        except RuntimeError:  # 事件循环已关闭
            pass

    # -------------------------------------------------------------- 订阅
    def attach(self, sub: Subscription, cursor: str | None) -> Backlog:
        """登记订阅并取补发帧。登记与取缓冲在同一把锁里：之后发出的帧只走实时推送，不会和补发重复。"""
        with self._lock:
            self._subs.setdefault(sub.topic, set()).add(sub)
            ring = self._rings.get(sub.topic)
            missed = ring.after(cursor) if (ring and cursor) else None
        logger.info(
            "subscribe topic=%s author=%s seat=%s cursor=%s", sub.topic, sub.view.is_author, sub.view.seat_id, cursor
        )
        if not cursor:
            return Backlog()
        if missed is None:
            return Backlog(resync="evicted" if (ring and ring.frames) else "restarted")
        return Backlog(frames=tuple(missed))

    def detach(self, sub: Subscription) -> None:
        with self._lock:
            subs = self._subs.get(sub.topic)
            if subs is not None:
                subs.discard(sub)
                if not subs:
                    del self._subs[sub.topic]
        logger.info("unsubscribe topic=%s", sub.topic)

    def subscriber_count(self, topic: Topic) -> int:
        with self._lock:
            return len(self._subs.get(topic, ()))


__all__ = [
    "AUTHOR_ONLY",
    "EVERYONE",
    "Backlog",
    "Broadcaster",
    "Frame",
    "FrameSink",
    "FrameSpec",
    "Reducer",
    "ResyncReason",
    "Subscription",
    "Topic",
    "Viewer",
    "Visibility",
    "allows",
]
