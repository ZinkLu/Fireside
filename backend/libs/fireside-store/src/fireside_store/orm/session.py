"""会话上下文（照 puzle-apps ``puzle_repository.contexts``）：会话放在 contextvar 里，仓储无状态。

- ``setup_db(engine, bus=…, clock=…)`` 在启动时调用一次；
- ``get_current_session()``：当前 asyncio 任务没有会话就新建一个（任务结束时自动关闭）；子任务不共享父任务的会话
  （SQLAlchemy 的会话不能跨任务使用）；
- 事务内的领域事件放在 ``_pending_events``，由 ``@transaction`` 在最外层提交成功后派发；
- 只读路径不需要装饰器，也不开事务：逐语句自动提交，每条查询都看到最新已提交的数据（见 ``orm/engine.py``）。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import replace

from fireside_kernel.clock import Clock, SystemClock
from fireside_kernel.events import DomainEvent, EventBus, InProcessEventBus
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

logger = logging.getLogger(__name__)

PostCommitHook = Callable[[], Awaitable[None]]


class DatabaseNotInitializedError(RuntimeError):
    """``setup_db()`` 还没调用。"""


_session_context: ContextVar[AsyncSession | None] = ContextVar("fireside_session", default=None)
# 检测跨任务使用会话（SQLAlchemy 不允许）
_task_id_context: ContextVar[int | None] = ContextVar("fireside_session_task", default=None)
# 嵌套事务深度：只有最外层提交
_transaction_depth: ContextVar[int] = ContextVar("fireside_transaction_depth", default=0)
_post_commit_hooks: ContextVar[list[PostCommitHook] | None] = ContextVar("fireside_post_commit_hooks", default=None)
_pending_events: ContextVar[list[DomainEvent] | None] = ContextVar("fireside_pending_events", default=None)


class _Registry:
    """进程级的数据库句柄（与 puzle-apps 一样是全局的：一个进程一个库）。"""

    engine: AsyncEngine | None = None
    session_maker: async_sessionmaker[AsyncSession] | None = None
    bus: EventBus = InProcessEventBus()
    clock: Clock = SystemClock()


_registry = _Registry()


def setup_db(engine: AsyncEngine, *, bus: EventBus | None = None, clock: Clock | None = None) -> None:
    """启动时调用一次。重复调用（例如测试里换库）会替换全局句柄。"""
    if _registry.engine is not None and _registry.engine is not engine:
        logger.info("database context re-initialized (previous engine replaced)")
    _registry.engine = engine
    _registry.session_maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    _registry.bus = bus or InProcessEventBus()
    _registry.clock = clock or SystemClock()


def get_engine() -> AsyncEngine:
    if _registry.engine is None:
        raise DatabaseNotInitializedError("database not initialized; call setup_db() at startup")
    return _registry.engine


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    if _registry.session_maker is None:
        raise DatabaseNotInitializedError("database not initialized; call setup_db() at startup")
    return _registry.session_maker


def get_bus() -> EventBus:
    return _registry.bus


def get_clock() -> Clock:
    return _registry.clock


def _current_task_id() -> int | None:
    try:
        task = asyncio.current_task()
    except RuntimeError:
        return None
    return id(task) if task is not None else None


def get_current_session() -> AsyncSession:
    """当前任务的会话；没有就新建（任务结束时自动关闭）。"""
    session = _session_context.get()
    task_id = _current_task_id()
    if session is None or _task_id_context.get() != task_id:
        session = get_sessionmaker()()
        task = asyncio.current_task()
        if task is not None:
            created = session

            def _close(_: object) -> None:
                try:
                    loop = asyncio.get_event_loop()
                except RuntimeError:
                    return
                if not loop.is_closed():
                    loop.create_task(created.close())

            task.add_done_callback(_close)
        _session_context.set(session)
        _task_id_context.set(task_id)
        _transaction_depth.set(0)
        _post_commit_hooks.set(None)
        _pending_events.set(None)
    return session


async def close_current_session() -> None:
    """结束当前会话（每个 HTTP 请求结束时调用；长连接上的任务会跨多个请求）。"""
    session = _session_context.get()
    if session is not None:
        await session.close()
    _session_context.set(None)
    _task_id_context.set(None)
    _transaction_depth.set(0)
    _post_commit_hooks.set(None)
    _pending_events.set(None)


def in_transaction() -> bool:
    return _transaction_depth.get() > 0


def add_post_commit_hook(hook: PostCommitHook) -> None:
    """登记一个提交成功后执行的钩子（必须身处 ``@transaction`` 内）。"""
    hooks = _post_commit_hooks.get()
    if hooks is None:
        raise RuntimeError("post-commit hooks require an active @transaction")
    hooks.append(hook)


def collect_event(event: DomainEvent) -> None:
    """收集领域事件：在事务内则提交后派发；不在事务内（只读路径不该产生事件）直接报错。"""
    events = _pending_events.get()
    if events is None:
        raise RuntimeError(f"domain event {event.name} collected outside of a @transaction")
    if event.occurred_at is None:
        event = replace(event, occurred_at=_registry.clock.now())
    events.append(event)


__all__ = [
    "DatabaseNotInitializedError",
    "PostCommitHook",
    "add_post_commit_hook",
    "close_current_session",
    "collect_event",
    "get_bus",
    "get_clock",
    "get_current_session",
    "get_engine",
    "get_sessionmaker",
    "in_transaction",
    "setup_db",
]
