"""BaseService —— 自动装配的 Service 基类（照 puzle-script-ioc 的 ``BaseService``）。

子类自动成为 kw_only dataclass；依赖写成有类型的字段，``construct`` 时从容器解析：

- 字段类型是 ``BaseService`` 子类 → ``container.load``；
- 字段类型已在容器上绑定（领域包 ``domain/ports.py`` 的 Protocol、配置类等）→ ``container.resolve``；
- 有缺省值的字段是私有状态，不解析。

约定（避免 import 循环、让依赖只在类型层面出现）::

    from fireside_world.domain.ports import FactRepository  # Protocol：正常 import

    if TYPE_CHECKING:
        from fireside_world.application.facts import FactService  # Service：只在类型检查时 import


    class CurationService(BaseService):
        facts: FactRepository
        fact_service: FactService  # 字符串注解（模块开头 ``from __future__ import annotations``）

Service 类型只在 ``TYPE_CHECKING`` 下 import，运行时按类名在登记表里找到它；
所以 **Service 类名全局唯一**，且被依赖的 Service 所在模块必须先被 import（组合根负责，见 ``install``）。
"""

from __future__ import annotations

import dataclasses
import logging
from typing import TYPE_CHECKING, Any, ClassVar, Self, dataclass_transform, get_type_hints

if TYPE_CHECKING:
    from fireside_ioc.application import ApplicationContainer

logger = logging.getLogger(__name__)

#: 类名 → Service 类。``TYPE_CHECKING`` 下 import 的 Service 注解在运行时靠它解析。
_SERVICES: dict[str, type[BaseService]] = {}


def registered_services() -> dict[str, type[BaseService]]:
    return dict(_SERVICES)


def _register(cls: type[BaseService]) -> None:
    name = cls.__name__
    prev = _SERVICES.get(name)
    if prev is not None and (prev.__module__, prev.__qualname__) != (cls.__module__, cls.__qualname__):
        raise TypeError(
            f"Service 类名必须唯一：{cls.__module__}.{cls.__qualname__} 与 {prev.__module__}.{prev.__qualname__} 重名"
        )
    _SERVICES[name] = cls


@dataclass_transform(kw_only_default=True)
class _BaseServiceMeta:
    def __init_subclass__(cls, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        dataclasses.dataclass(cls, kw_only=True)
        if cls.__dict__.get("__abstract_service__", False) is not True:
            _register(cls)  # pyrefly: ignore[bad-argument-type]  # 运行时 cls 一定是 BaseService 子类


class BaseService(_BaseServiceMeta):
    """全部 Service 的基类。依赖写成有类型的字段，见模块文档。"""

    #: 设为 True 的中间基类不进登记表（只给子类继承字段用）。
    __abstract_service__: ClassVar[bool] = True

    container: ApplicationContainer

    @classmethod
    async def construct(cls, container: ApplicationContainer, **manual_deps: object) -> Self:
        resolved = await cls._resolve_dependencies(container)
        resolved.update(manual_deps)
        return cls(**resolved)

    @classmethod
    def _hints(cls, container: ApplicationContainer) -> dict[str, Any]:
        # 不传 globalns：get_type_hints 用 MRO 上每个类自己的模块全局解析注解；
        # 只在 TYPE_CHECKING 下 import 的 Service 名与容器类型经 localns 注入。
        localns: dict[str, object] = {
            **_SERVICES,
            "BaseService": BaseService,
            "ApplicationContainer": type(container),
        }
        try:
            return get_type_hints(cls, localns=localns)
        except NameError as exc:
            raise RuntimeError(
                f"{cls.__qualname__} 的依赖注解解析失败：{exc}。"
                "被依赖的 Service 模块须已 import（组合根的 install 负责）；Protocol 依赖要正常 import。"
            ) from exc

    @classmethod
    async def _resolve_dependencies(cls, container: ApplicationContainer) -> dict[str, Any]:
        # 值的类型由各字段注解决定、在运行时逐个解析，这里只能是异构字典（机制层唯一的 Any）
        kwargs: dict[str, Any] = {"container": container}
        hints = cls._hints(container)
        for field in dataclasses.fields(cls):
            if field.name in kwargs:
                continue
            if field.default is not dataclasses.MISSING or field.default_factory is not dataclasses.MISSING:
                continue
            field_type = hints.get(field.name)
            if not isinstance(field_type, type):
                raise TypeError(f"{cls.__qualname__}.{field.name}: 依赖字段必须注解为一个类型，得到 {field_type!r}")
            if issubclass(field_type, BaseService):
                kwargs[field.name] = await container.load(field_type)
            elif container.is_bound(field_type):
                kwargs[field.name] = await container.resolve(field_type)
            else:
                raise LookupError(
                    f"{cls.__qualname__}.{field.name}: {field_type.__module__}.{field_type.__qualname__} "
                    "既不是 Service 也没有绑定实现"
                )
        logger.debug("ioc: constructed %s deps=%s", cls.__qualname__, sorted(kwargs))
        return kwargs
