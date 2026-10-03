"""按需加载 Service 与绑定实现，单例缓存（照 puzle-script-ioc 的 loader）。

第一次访问在 ``DynamicContainer`` 上登记一个 provider，之后返回缓存的实例。
provider 的属性名按"模块路径 + 限定名"生成，不同模块里同名的类不会抢同一个槽位。
"""

from __future__ import annotations

import inspect
import logging
import re
from collections.abc import Callable
from typing import TYPE_CHECKING, cast

from dependency_injector import providers

if TYPE_CHECKING:
    from fireside_ioc.application import ApplicationContainer
    from fireside_ioc.base_service import BaseService

logger = logging.getLogger(__name__)


def _to_snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def provider_key(cls: type, *, prefix: str = "") -> str:
    """不冲突的 provider 属性名：``模块.限定名`` 转 snake_case，非标识符字符换成 ``_``。"""
    qualified = f"{cls.__module__}.{cls.__qualname__}"
    return prefix + re.sub(r"[^0-9a-z_]", "_", _to_snake(qualified))


async def load_service[S: BaseService](container: ApplicationContainer, cls: type[S]) -> S:
    """返回 *cls* 的缓存单例，经 ``cls.construct`` 构造（依赖按字段类型注入）。

    第一次调用时登记 ``Singleton(Resource(cls.construct, container=...))``，
    ``shutdown_resources`` 因而能统一回收。
    """
    attr_name = provider_key(cls, prefix="svc__")
    if not hasattr(container, attr_name):
        # Singleton(Resource(...)) 的双层包装是 dependency-injector 的惯用法（puzle 同），它的存根不认这种嵌套
        provider = providers.Singleton(
            providers.Resource(cls.construct, container=container)  # pyrefly: ignore[bad-argument-type]
        )
        provider.enable_async_mode()
        container.set_provider(attr_name, provider)
        logger.debug("ioc: registered service %s", cls.__qualname__)
    provider = getattr(container, attr_name)
    # dependency-injector 的 provider 类型不带参数；登记时的工厂决定了取出来的就是 cls 的实例。
    return cast("S", await provider.async_())


def bind_provider(container: ApplicationContainer, proto: type, factory: Callable[[], object]) -> None:
    """把 *proto*（Protocol 或具体类）绑定到 *factory* 产出的单例。重复绑定即覆盖（测试替身用）。

    *factory* 是异步生成器函数时按资源登记：``dispose`` 时执行 ``yield`` 之后的清理。
    """
    attr_name = provider_key(proto, prefix="bind__")
    if inspect.isasyncgenfunction(factory) or inspect.isgeneratorfunction(factory):
        provider = providers.Singleton(providers.Resource(factory))
    else:
        provider = providers.Singleton(factory)
    provider.enable_async_mode()
    container.set_provider(attr_name, provider)
    logger.debug("ioc: bound %s", proto.__qualname__)


def has_binding(container: ApplicationContainer, proto: type) -> bool:
    return hasattr(container, provider_key(proto, prefix="bind__"))


async def resolve_binding[T](container: ApplicationContainer, proto: type[T]) -> T:
    attr_name = provider_key(proto, prefix="bind__")
    if not hasattr(container, attr_name):
        raise LookupError(f"ioc: {proto.__module__}.{proto.__qualname__} 没有绑定实现")
    provider = getattr(container, attr_name)
    return cast("T", await provider.async_())
