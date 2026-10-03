"""仓储容器端口（取代旧的 UnitOfWork；05-cross-cutting.md §6，14-store.md §4.9）。

约定（与 puzle-apps 一致）：

- 事务边界由组合层（server 路由 / 后台任务 / CLI）的 ``@transaction`` 装饰器决定，**应用层用例从不开 / 提交事务**；
- 会话放在上下文变量里，仓储实例无状态，所以 ``Repositories`` 是进程级单例，以第一个参数传给用例；
- 用例里产生的领域事件用 ``repos.collect(event)`` 收集，最外层事务提交成功后才派发到总线，回滚即丢弃。

各领域包在自己的 ``domain/ports.py`` 里以 Protocol 声明需要的仓储属性（结构化子类型），
``fireside_store.SqlRepositories`` 同时满足全部这些 Protocol。
"""

from __future__ import annotations

from contextlib import AbstractAsyncContextManager
from typing import Protocol

from fireside_kernel.clock import Clock
from fireside_kernel.events import DomainEvent


class TransactionScope(Protocol):
    """开一个写事务的作用域（``fireside_store.transaction_scope``）。给比 store 低层、又需要自己写一笔的包用
    （账本、缓存、调用记录、后台执行器的分步写入）：``async with scope(): await repos.usage.add(...)``。
    已经身处事务时是虚拟嵌套（并入外层，不单独提交）。是 Protocol 而不是别名，才能作为 Service 字段类型注入。
    """

    def __call__(self) -> AbstractAsyncContextManager[None]: ...


class Repositories(Protocol):
    @property
    def clock(self) -> Clock: ...

    def collect(self, event: DomainEvent) -> None:
        """在当前事务里收集领域事件；最外层事务提交后派发。"""
        ...


__all__ = ["Repositories", "TransactionScope"]
