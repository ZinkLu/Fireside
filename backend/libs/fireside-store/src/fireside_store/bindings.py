"""仓储绑定：把各领域包声明的仓储 Protocol 绑定到 SQL 实现（IoC 组合的一部分，见 ``fireside_ioc``）。

各领域包在 ``domain/ports.py`` 里用聚合 Protocol（``WorldRepos`` 等）声明自己要的仓储：
每个属性的返回类型是一个仓储 Protocol，属性名与 ``SqlRepositories`` 上的同名属性对应。
这里逐个聚合读出"属性名 → Protocol"，把 Protocol 绑定到 ``SqlRepositories`` 的那个属性；
Service 因此可以直接把仓储 Protocol 写成字段::

    class EntityService(BaseService):
        entities: EntityRepository

聚合 Protocol 本身也绑定到 ``SqlRepositories``（少数需要整包仓储的地方用）。
另绑 ``Clock``（随会话上下文取）、``EventCollector`` 与 ``TransactionScope``。

领域包的 import 一律在 ``install`` 里局部进行：store 依赖全部领域包，但只在组装时才需要它们。
"""

from __future__ import annotations

import inspect
import logging
from datetime import datetime
from typing import TYPE_CHECKING, get_type_hints

from fireside_kernel.clock import Clock
from fireside_kernel.events import EventCollector
from fireside_kernel.repositories import Repositories, TransactionScope

from fireside_store.orm.transaction import transaction_scope
from fireside_store.repositories import SqlRepositories

if TYPE_CHECKING:
    from fireside_ioc import ApplicationContainer

logger = logging.getLogger(__name__)

#: ``Repositories`` 自带的成员，不当作仓储绑定（单独处理）。
_KERNEL_MEMBERS = frozenset({"clock", "collect"})


class _ContextClock:
    """``Clock`` 的绑定：每次取 ``SqlRepositories.clock``（数据库绑定的时钟随上下文变化，不能缓存一个实例）。"""

    def __init__(self, repos: SqlRepositories) -> None:
        self._repos = repos

    def now(self) -> datetime:
        return self._repos.clock.now()


def _aggregates() -> list[type]:
    from fireside_access.domain.ports import AccessRepos
    from fireside_adjudication.domain.ports import AdjudicationRepos
    from fireside_agents.ports import AgentsRepos
    from fireside_authoring.domain.ports import AuthoringRepos
    from fireside_channel.domain.ports import ChannelRepos
    from fireside_curation.domain.ports import CurationRepos
    from fireside_export.domain.ports import ExportRepos
    from fireside_export.domain.publication_ports import PublicationRepos
    from fireside_import.domain.ports import ImportRepos
    from fireside_insight.domain.ports import InsightRepos
    from fireside_llm.ports import LlmRepos
    from fireside_media.domain.ports import MediaRepos
    from fireside_memory.domain.ports import MemoryRepos
    from fireside_rehearsal.domain.ports import RehearsalRepos
    from fireside_theme.domain.ports import ThemeRepos
    from fireside_timeline.domain.ports import TimelineRepos
    from fireside_world.domain.ports import WorldRepos

    return [
        AuthoringRepos,
        WorldRepos,
        TimelineRepos,
        ThemeRepos,
        ChannelRepos,
        AccessRepos,
        AdjudicationRepos,
        CurationRepos,
        InsightRepos,
        MemoryRepos,
        MediaRepos,
        ExportRepos,
        PublicationRepos,
        ImportRepos,
        RehearsalRepos,
        LlmRepos,
        AgentsRepos,
    ]


def repository_protocols(aggregate: type) -> dict[str, type]:
    """聚合 Protocol 的"属性名 → 仓储 Protocol"（含继承来的属性）。"""
    out: dict[str, type] = {}
    for klass in reversed(aggregate.__mro__):
        for name, member in vars(klass).items():
            if name in _KERNEL_MEMBERS or not isinstance(member, property) or member.fget is None:
                continue
            proto = get_type_hints(member.fget).get("return")
            if not inspect.isclass(proto):
                raise TypeError(f"{aggregate.__qualname__}.{name} 的返回注解必须是一个类型，得到 {proto!r}")
            out[name] = proto
    return out


#: 含 Service 的包：``register_services`` 逐个 import 它们的 ``application`` 包，让 Service 进 IoC 登记表。
SERVICE_PACKAGES = (
    "fireside_authoring.application",
    "fireside_world.application",
    "fireside_timeline.application",
    "fireside_theme.application",
    "fireside_channel.application",
    "fireside_access.application",
    "fireside_adjudication.application",
    "fireside_curation.application",
    "fireside_insight.application",
    "fireside_memory.application",
    "fireside_agents.application",
    "fireside_media.application",
    "fireside_export.application",
    "fireside_import.application",
    "fireside_rehearsal.application",
    "fireside_rehearsal.agents.hosted",
)


def register_services() -> None:
    """import 全部 Service 模块（局部 import）：``TYPE_CHECKING`` 下声明的 Service 依赖运行时按类名解析，须先登记。"""
    import importlib

    for name in SERVICE_PACKAGES:
        importlib.import_module(name)


def install(container: ApplicationContainer, repos: SqlRepositories) -> None:
    """在 *container* 上绑定全部仓储 Protocol、聚合 Protocol 与内核端口。"""
    bound: dict[type, str] = {}
    for aggregate in _aggregates():
        container.bind_instance(aggregate, repos)
        for attr, proto in repository_protocols(aggregate).items():
            prev = bound.get(proto)
            if prev is not None and prev != attr:
                raise TypeError(f"{proto.__qualname__} 同时声明为 repos.{prev} 与 repos.{attr}，无法唯一绑定")
            if prev is None:
                container.bind_instance(proto, getattr(repos, attr))
                bound[proto] = attr
    container.bind_instance(Repositories, repos)
    container.bind_instance(SqlRepositories, repos)
    container.bind_instance(EventCollector, repos)
    container.bind_instance(Clock, _ContextClock(repos))
    container.bind_instance(TransactionScope, transaction_scope)
    register_services()
    logger.debug("store bindings installed: %d repository protocols", len(bound))


__all__ = ["SERVICE_PACKAGES", "install", "register_services", "repository_protocols"]
