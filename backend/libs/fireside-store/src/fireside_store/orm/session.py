"""Task-local sessions, transaction nesting and post-commit hooks."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import replace

import anyio
from fireside_kernel.clock import Clock, SystemClock
from fireside_kernel.events import DomainEvent, EventBus, InProcessEventBus
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

logger = logging.getLogger(__name__)

PostCommitHook = Callable[[], Awaitable[None]]

CLOSE_TIMEOUT_S = 5.0


class DatabaseNotInitializedError(RuntimeError):
    """The process database has not been bound."""


_session_context: ContextVar[AsyncSession | None] = ContextVar("fireside_session", default=None)
# SQLAlchemy sessions cannot be shared across tasks.
_task_id_context: ContextVar[int | None] = ContextVar("fireside_session_task", default=None)
# Only the outermost transaction commits.
_transaction_depth: ContextVar[int] = ContextVar("fireside_transaction_depth", default=0)
_post_commit_hooks: ContextVar[list[PostCommitHook] | None] = ContextVar("fireside_post_commit_hooks", default=None)
_pending_events: ContextVar[list[DomainEvent] | None] = ContextVar("fireside_pending_events", default=None)


class _Registry:
    """Process database, event bus and clock."""

    engine: AsyncEngine | None = None
    session_maker: async_sessionmaker[AsyncSession] | None = None
    bus: EventBus = InProcessEventBus()
    clock: Clock = SystemClock()


_registry = _Registry()


def setup_db(engine: AsyncEngine, *, bus: EventBus | None = None, clock: Clock | None = None) -> None:
    """Bind the process to a database and a fresh session factory."""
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
    """Reuse only a session created by the current task."""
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

            session.info["task_cleanup"] = _close
            task.add_done_callback(_close)
        _session_context.set(session)
        _task_id_context.set(task_id)
        _transaction_depth.set(0)
        _post_commit_hooks.set(None)
        _pending_events.set(None)
    return session


async def close_current_session() -> None:
    """Release the connection even if the caller is cancelled."""
    task = asyncio.current_task()
    session = _session_context.get() if _task_id_context.get() == _current_task_id() else None
    _session_context.set(None)
    _task_id_context.set(None)
    _transaction_depth.set(0)
    _post_commit_hooks.set(None)
    _pending_events.set(None)
    if session is not None:
        callback = session.info.pop("task_cleanup", None)
        if task is not None and callback is not None:
            task.remove_done_callback(callback)
        with anyio.move_on_after(CLOSE_TIMEOUT_S, shield=True) as scope:
            await session.close()
        if scope.cancelled_caught:
            logger.warning("database session did not close within %.0fs", CLOSE_TIMEOUT_S)


def in_transaction() -> bool:
    return _transaction_depth.get() > 0


def add_post_commit_hook(hook: PostCommitHook) -> None:
    """Register an asynchronous hook for a successful outer commit."""
    hooks = _post_commit_hooks.get()
    if hooks is None:
        raise RuntimeError("post-commit hooks require an active @transaction")
    hooks.append(hook)


def collect_event(event: DomainEvent) -> None:
    """Buffer the event in the current write transaction."""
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
