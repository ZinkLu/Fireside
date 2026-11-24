"""Declarative service dependency injection."""

from __future__ import annotations

import dataclasses
import logging
from typing import TYPE_CHECKING, Any, ClassVar, Self, dataclass_transform, get_type_hints

if TYPE_CHECKING:
    from fireside_ioc.application import ApplicationContainer

logger = logging.getLogger(__name__)

# Service registry for annotations imported only under TYPE_CHECKING.
_SERVICES: dict[str, type[BaseService]] = {}


def _register(cls: type[BaseService]) -> None:
    name = cls.__name__
    prev = _SERVICES.get(name)
    if prev is not None and (prev.__module__, prev.__qualname__) != (cls.__module__, cls.__qualname__):
        raise TypeError(f"Service names must be unique: {name} in {cls.__module__} and {prev.__module__}")
    _SERVICES[name] = cls


@dataclass_transform(kw_only_default=True)
class _BaseServiceMeta:
    def __init_subclass__(cls, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        dataclasses.dataclass(cls, kw_only=True)
        if cls.__dict__.get("__abstract_service__", False) is not True:
            _register(cls)  # pyrefly: ignore[bad-argument-type]  # The runtime class derives from BaseService.


class BaseService(_BaseServiceMeta):
    """Base class for services with typed, injected fields."""

    # Intermediate base classes share fields without registering as services.
    __abstract_service__: ClassVar[bool] = True

    container: ApplicationContainer

    @classmethod
    async def construct(cls, container: ApplicationContainer, **manual_deps: object) -> Self:
        resolved = await cls._resolve_dependencies(container)
        resolved.update(manual_deps)
        return cls(**resolved)

    @classmethod
    def _hints(cls, container: ApplicationContainer) -> dict[str, Any]:
        # Resolve each base class's annotations against its own module globals.
        # Supply service annotations and the container type as local names.
        localns: dict[str, object] = {
            **_SERVICES,
            "BaseService": BaseService,
            "ApplicationContainer": type(container),
        }
        try:
            return get_type_hints(cls, localns=localns)
        except NameError as exc:
            raise RuntimeError(
                f"{cls.__qualname__} has an unresolved dependency annotation: {exc}. "
                "Import service modules in the composition root and import Protocol dependencies at runtime."
            ) from exc

    @classmethod
    async def _resolve_dependencies(cls, container: ApplicationContainer) -> dict[str, Any]:
        # Each injected field is resolved against its own runtime type.
        kwargs: dict[str, Any] = {"container": container}
        hints = cls._hints(container)
        for field in dataclasses.fields(cls):
            if field.name in kwargs:
                continue
            if field.default is not dataclasses.MISSING or field.default_factory is not dataclasses.MISSING:
                continue
            field_type = hints.get(field.name)
            if not isinstance(field_type, type):
                raise TypeError(f"{cls.__qualname__}.{field.name}: expected a type annotation, got {field_type!r}")
            if issubclass(field_type, BaseService):
                kwargs[field.name] = await container.load(field_type)
            elif container.is_bound(field_type):
                kwargs[field.name] = await container.resolve(field_type)
            else:
                raise LookupError(
                    f"{cls.__qualname__}.{field.name}: {field_type.__module__}.{field_type.__qualname__} "
                    "is neither a Service nor a bound dependency"
                )
        logger.debug("ioc: constructed %s deps=%s", cls.__qualname__, sorted(kwargs))
        return kwargs
