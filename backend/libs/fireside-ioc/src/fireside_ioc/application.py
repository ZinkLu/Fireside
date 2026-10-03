"""IoC 容器（照 puzle-script-ioc 的 ``ApplicationContainer``）。

本包只是机制：一个扁平的 ``DynamicContainer``，加上按需加载的 Service 单例与"类型 → 实现"的绑定。
它不认识任何业务——哪个 Protocol 由哪个实现提供、有哪些基础资源，是组合根的事
（仓储绑定见 ``fireside_store.bindings``，应用组装见 ``fireside_server.composition``）。

Service 的依赖写成有类型的字段（见 :class:`~fireside_ioc.base_service.BaseService`）：

- 字段类型是 ``BaseService`` 子类 → ``load``；
- 字段类型是已绑定的类型（多为领域包 ``domain/ports.py`` 里的 Protocol）→ ``resolve``。
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from dependency_injector import containers, providers

from fireside_ioc.loader import bind_provider, has_binding, load_service, provider_key, resolve_binding

if TYPE_CHECKING:
    from fireside_ioc.base_service import BaseService

logger = logging.getLogger(__name__)


class ApplicationContainer(containers.DynamicContainer):
    """按需加载的 IoC 容器，底层是 ``dependency-injector``。

    Service 与绑定都缓存为单例 provider；``dispose()`` 按登记的逆序回收全部资源。
    """

    def __init__(self, **overriding_providers: Any) -> None:  # noqa: ANN401 - 透传给 DynamicContainer
        super().__init__(**overriding_providers)

    # -- 公开接口 ------------------------------------------------------------

    async def load[S: BaseService](self, cls: type[S]) -> S:
        """加载（或取缓存的）Service 单例，经 ``BaseService.construct`` 注入依赖。"""
        return await load_service(self, cls)

    def bind[T](self, proto: type[T], factory: Callable[[], T]) -> None:
        """把 *proto* 绑定到 *factory* 产出的单例；实现一般在 *factory* 里局部 import。"""
        bind_provider(self, proto, factory)

    def bind_async[T](self, proto: type[T], factory: Callable[[], Awaitable[T]]) -> None:
        """把 *proto* 绑定到异步工厂的结果（单例）——实现本身要从容器 ``load`` 时用，如 ``lambda: self.load(Impl)``。"""
        bind_provider(self, proto, factory)

    def bind_instance[T](self, proto: type[T], instance: T) -> None:
        """绑定一个现成的实例（配置对象、测试替身）。"""
        bind_provider(self, proto, lambda: instance)

    def provide[S: BaseService](self, cls: type[S], instance: S) -> None:
        """用现成的实例顶替某个 Service（测试替身）；必须在第一次 ``load`` 之前调用。"""
        provider = providers.Object(instance)
        provider.enable_async_mode()
        self.set_provider(provider_key(cls, prefix="svc__"), provider)

    def is_bound(self, proto: type) -> bool:
        return has_binding(self, proto)

    async def resolve[T](self, proto: type[T]) -> T:
        """取 *proto* 绑定的实现（单例）。"""
        return await resolve_binding(self, proto)

    async def dispose(self) -> None:
        """回收全部受管资源（Resource 型绑定的清理段、Service）。"""
        result = self.shutdown_resources()
        if result is not None:
            await result
        logger.debug("ioc: container disposed")
