from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING, Protocol

import pytest
from dependency_injector import containers
from fireside_ioc import ApplicationContainer, BaseService

if TYPE_CHECKING:
    from tests_ioc_services import _LateService  # noqa: F401 - 只在类型层面出现


class Greeter(Protocol):
    def greet(self) -> str: ...


class _EnglishGreeter:
    def greet(self) -> str:
        return "hello"


class _ParentService(BaseService):
    greeter: Greeter

    def hi(self) -> str:
        return self.greeter.greet()


class _ChildService(BaseService):
    parent: _ParentService
    note: str = "private"


class _UsesLateService(BaseService):
    late: _LateService  # 只在 TYPE_CHECKING 下 import：按类名从登记表解析


class _LateService(BaseService):
    pass


class _Unbound(BaseService):
    greeter: Greeter


def test_container_is_dynamic_container() -> None:
    assert issubclass(ApplicationContainer, containers.DynamicContainer)


def test_service_is_kw_only_dataclass() -> None:
    assert dataclasses.is_dataclass(_ChildService)
    fields = {f.name: f for f in dataclasses.fields(_ChildService)}
    assert set(fields) == {"container", "parent", "note"}
    assert fields["note"].default == "private"


async def test_protocol_binding_and_service_dependency() -> None:
    c = ApplicationContainer()
    c.bind(Greeter, _EnglishGreeter)
    child = await c.load(_ChildService)
    assert child.parent.hi() == "hello"
    assert child.note == "private"
    assert await c.load(_ChildService) is child  # 单例
    assert await c.load(_ParentService) is child.parent
    await c.dispose()


async def test_type_checking_only_service_resolves_by_name() -> None:
    c = ApplicationContainer()
    svc = await c.load(_UsesLateService)
    assert isinstance(svc.late, _LateService)


async def test_unbound_protocol_fails_loudly() -> None:
    c = ApplicationContainer()
    with pytest.raises(LookupError, match="没有绑定实现|既不是 Service"):
        await c.load(_Unbound)


async def test_provide_overrides_service() -> None:
    c = ApplicationContainer()
    c.bind(Greeter, _EnglishGreeter)
    fake = _ParentService(container=c, greeter=_EnglishGreeter())
    c.provide(_ParentService, fake)
    child = await c.load(_ChildService)
    assert child.parent is fake


async def test_resource_binding_cleans_up() -> None:
    closed: list[bool] = []

    async def make():  # noqa: ANN202
        yield _EnglishGreeter()
        closed.append(True)

    c = ApplicationContainer()
    c.bind(Greeter, make)
    assert (await c.resolve(Greeter)).greet() == "hello"
    await c.dispose()
    assert closed == [True]


def test_duplicate_service_names_rejected() -> None:
    with pytest.raises(TypeError, match="唯一"):
        type("_ParentService", (BaseService,), {"__module__": "elsewhere", "__annotations__": {}})
