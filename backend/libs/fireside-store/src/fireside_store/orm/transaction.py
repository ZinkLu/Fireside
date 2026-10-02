"""事务装饰器（照 puzle-apps ``puzle_repository.decorator.transaction``）。

1. 当前任务没有会话就新建；嵌套调用复用同一个会话与事务（虚拟嵌套，不用保存点）；
2. 只有最外层提交；任何异常回滚；
3. 写事务以 ``BEGIN IMMEDIATE`` 开始（SQLite 单写者：一开始就拿写锁，避免读锁升级死锁）；
4. 事务期间 ``fireside_kernel.context.write_transaction`` 为真——网关据此拒绝在写事务里调用模型；
5. 提交成功后：派发收集到的领域事件，再执行 post-commit 钩子；
6. 数据库异常一律翻译成 ``DomainError``（触发器的 ``ERR:<CODE>`` 等）。

用法::

    @transaction
    async def create_world(body: WorldIn) -> World:
        return await worlds_uc.create_world(repos, name=body.name)

也可以写成上下文管理器（``async with transaction_scope(): …``），给不便加装饰器的组合代码用。
"""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator, Callable, Coroutine
from contextlib import asynccontextmanager
from functools import wraps
from typing import ParamSpec, TypeVar

from fireside_kernel.context import write_transaction
from fireside_kernel.errors import DomainError
from fireside_kernel.events import DomainEvent
from fireside_store.orm.errors import translate_db_error
from fireside_store.orm.session import (
    PostCommitHook,
    _pending_events,
    _post_commit_hooks,
    _transaction_depth,
    get_bus,
    get_current_session,
)
from sqlalchemy.exc import SQLAlchemyError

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
        if session.in_transaction():  # 兜底：会话上若残留未结束的事务，先结束它，再以写意图（BEGIN IMMEDIATE）重开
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
    """提交成功之后：发布领域事件，再逐个跑提交后钩子（钩子失败只记日志）。"""
    if events:
        logger.debug("transaction committed; publishing %d event(s): %s", len(events), [e.name for e in events])
        get_bus().publish(events)
    for hook in hooks:
        try:
            await hook()
        except Exception:  # noqa: BLE001 - 提交已经成功，钩子失败只记日志
            logger.exception("post-commit hook failed")


def transaction(func: Callable[P, Coroutine[None, None, R]]) -> Callable[P, Coroutine[None, None, R]]:
    """把一个 async 函数包进事务（见模块文档）。"""

    @wraps(func)
    async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        async with transaction_scope():
            return await func(*args, **kwargs)

    return wrapper


__all__ = ["transaction", "transaction_scope"]
