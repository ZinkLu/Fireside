"""Application-scoped providers and service instances."""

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
    """Resolve typed dependencies and own application-scoped resources."""

    def __init__(self, **overriding_providers: Any) -> None:  # noqa: ANN401 - The dynamic container accepts provider-specific values.
        super().__init__(**overriding_providers)

    async def load[S: BaseService](self, cls: type[S]) -> S:
        """Load a service and its declared dependencies."""
        return await load_service(self, cls)

    def bind[T](self, proto: type[T], factory: Callable[[], T]) -> None:
        """Register a synchronous provider."""
        bind_provider(self, proto, factory)

    def bind_async[T](self, proto: type[T], factory: Callable[[], Awaitable[T]]) -> None:
        """Register an asynchronous provider."""
        bind_provider(self, proto, factory)

    def bind_instance[T](self, proto: type[T], instance: T) -> None:
        """Bind an existing instance to its declared type."""
        bind_provider(self, proto, lambda: instance)

    def provide[S: BaseService](self, cls: type[S], instance: S) -> None:
        """Supply a dependency to the container."""
        provider = providers.Object(instance)
        provider.enable_async_mode()
        self.set_provider(provider_key(cls, prefix="svc__"), provider)

    def is_bound(self, proto: type) -> bool:
        return has_binding(self, proto)

    async def resolve[T](self, proto: type[T]) -> T:
        """Resolve a registered dependency."""
        return await resolve_binding(self, proto)

    async def dispose(self) -> None:
        """Dispose of initialized resources."""
        result = self.shutdown_resources()
        if result is not None:
            await result
        logger.debug("ioc: container disposed")
