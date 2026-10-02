"""工作单元端口（05-cross-cutting.md §6）。

约定：**应用层用例从不自己开事务**，而是以 ``uow`` 为第一个参数被调用；
组合根（server / cli / 后台任务）负责 ``with uow_factory() as uow: …; uow.commit()``。
这样跨上下文的编排（如定稿：关子 channel → 物化候选 → 树前移）天然在同一事务内。

各领域包在自己的 ``domain/ports.py`` 中以 Protocol 声明所需的仓储属性（结构化子类型），
``fireside_store.SqliteUnitOfWork`` 同时满足全部这些 Protocol。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from fireside_kernel.clock import Clock
from fireside_kernel.events import DomainEvent


class UnitOfWork(Protocol):
    clock: Clock

    def collect(self, event: DomainEvent) -> None:
        """事务内收集领域事件；提交成功后由 UoW 派发到总线，回滚则丢弃。"""
        ...

    def commit(self) -> None: ...

    def rollback(self) -> None: ...

    def __enter__(self) -> UnitOfWork: ...

    def __exit__(self, *exc: object) -> None: ...


UnitOfWorkFactory = Callable[..., UnitOfWork]
