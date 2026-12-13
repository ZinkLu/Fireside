"""Short transactions with nested calls and post-commit publication."""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator, Callable, Coroutine
from contextlib import asynccontextmanager
from functools import wraps
from typing import ParamSpec, TypeVar

from fireside_kernel.context import write_transaction
from fireside_kernel.errors import DomainError
from fireside_kernel.events import DomainEvent
from sqlalchemy.exc import SQLAlchemyError

from fireside_store.orm.errors import translate_db_error
from fireside_store.orm.session import (
    PostCommitHook,
    _pending_events,
    _post_commit_hooks,
    _transaction_depth,
    get_bus,
    get_current_session,
)

logger = logging.getLogger(__name__)

P = ParamSpec("P")
R = TypeVar("R")


@asynccontextmanager
async def transaction_scope() -> AsyncGenerator[None, None]:
    session = get_current_session()
    depth = _transaction_depth.get()
    outermost = depth == 0
    _transaction_depth.set(depth + 1)
    if not outermost:
        try:
            yield
        finally:
            _transaction_depth.set(depth)
        return

    hooks_token = _post_commit_hooks.set([])
    events_token = _pending_events.set([])
    flag_token = write_transaction.set(True)
    committed = False
    try:
        # End any outstanding read transaction before acquiring the write lock with BEGIN IMMEDIATE.
        if session.in_transaction():
            await session.rollback()
        session.info["write_intent"] = True
        try:
            async with session.begin():
                yield
                if session.dirty or session.new or session.deleted:
                    await session.flush()
            committed = True
        except DomainError:
            raise
        except SQLAlchemyError as exc:
            err = translate_db_error(exc)
            logger.info("transaction rolled back: %s %s", err.code.value, err.message)
            raise err from exc
        finally:
            session.info["write_intent"] = False
        events = _pending_events.get() or []
        hooks = list(_post_commit_hooks.get() or [])
    finally:
        write_transaction.reset(flag_token)
        _transaction_depth.set(depth)
        if not committed:
            dropped = len(_pending_events.get() or [])
            if dropped:
                logger.debug("transaction rolled back; dropped %d domain event(s)", dropped)
        _pending_events.reset(events_token)
        _post_commit_hooks.reset(hooks_token)
        await session.close()
    await _after_commit(events, hooks)


async def _after_commit(events: list[DomainEvent], hooks: list[PostCommitHook]) -> None:
    """Deliver events and hooks after a successful outer commit."""
    if events:
        logger.debug("transaction committed; publishing %d event(s): %s", len(events), [e.name for e in events])
        get_bus().publish(events)
    for hook in hooks:
        try:
            await hook()
        except Exception:  # noqa: BLE001 - Hooks run after commit and report failures to the log.
            logger.exception("post-commit hook failed")


def transaction(func: Callable[P, Coroutine[None, None, R]]) -> Callable[P, Coroutine[None, None, R]]:
    """Wrap an application operation in a write transaction."""

    @wraps(func)
    async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        async with transaction_scope():
            return await func(*args, **kwargs)

    return wrapper


__all__ = ["transaction", "transaction_scope"]
