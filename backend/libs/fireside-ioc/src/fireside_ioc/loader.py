"""Resolve service annotations and construct the dependency graph."""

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
    """Get the registration key for a dependency."""
    qualified = f"{cls.__module__}.{cls.__qualname__}"
    return prefix + re.sub(r"[^0-9a-z_]", "_", _to_snake(qualified))


async def load_service[S: BaseService](container: ApplicationContainer, cls: type[S]) -> S:
    """Initialize a service and its required dependencies."""
    attr_name = provider_key(cls, prefix="svc__")
    if not hasattr(container, attr_name):
        # The provider stubs do not model a singleton wrapping a resource.
        provider = providers.Singleton(
            providers.Resource(cls.construct, container=container)  # pyrefly: ignore[bad-argument-type]
        )
        provider.enable_async_mode()
        container.set_provider(attr_name, provider)
        logger.debug("ioc: registered service %s", cls.__qualname__)
    provider = getattr(container, attr_name)
    # The registered factory guarantees that the provider returns an instance of cls.
    return cast("S", await provider.async_())


def bind_provider(container: ApplicationContainer, proto: type, factory: Callable[[], object]) -> None:
    """Register the implementation of a dependency."""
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
        raise LookupError(f"ioc: {proto.__module__}.{proto.__qualname__} has no bound implementation")
    provider = getattr(container, attr_name)
    return cast("T", await provider.async_())
