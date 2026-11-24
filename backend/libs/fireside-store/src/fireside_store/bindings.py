"""Bind application repository protocols to their SQL implementations."""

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

#: Handle these Repositories members separately from repository bindings.
_KERNEL_MEMBERS = frozenset({"clock", "collect"})


class _ContextClock:
    """Read the current database clock through the repository context."""

    def __init__(self, repos: SqlRepositories) -> None:
        self._repos = repos

    def now(self) -> datetime:
        return self._repos.clock.now()


def _aggregates() -> list[type]:
    from fireside_access.domain.ports import AccessRepos
    from fireside_agents.ports import AgentsRepos
    from fireside_authoring.domain.ports import AuthoringRepos
    from fireside_docs.domain.ports import DocsRepos
    from fireside_llm.ports import LlmRepos
    from fireside_media.domain.ports import MediaRepos
    from fireside_play.domain.ports import PlayRepos
    from fireside_world.domain.ports import WorldRepos

    return [AuthoringRepos, DocsRepos, WorldRepos, PlayRepos, AccessRepos, MediaRepos, LlmRepos, AgentsRepos]


def repository_protocols(aggregate: type) -> dict[str, type]:
    """Discover repository types declared on the aggregate protocol."""
    out: dict[str, type] = {}
    for klass in reversed(aggregate.__mro__):
        for name, member in vars(klass).items():
            if name in _KERNEL_MEMBERS or not isinstance(member, property) or member.fget is None:
                continue
            proto = get_type_hints(member.fget).get("return")
            if not inspect.isclass(proto):
                raise TypeError(f"{aggregate.__qualname__}.{name} must return a type, got {proto!r}")
            out[name] = proto
    return out


#: Import application modules to register their service classes with IoC.
SERVICE_PACKAGES = (
    "fireside_authoring.application",
    "fireside_docs.application",
    "fireside_world.application",
    "fireside_play.application",
    "fireside_access.application",
    "fireside_agents.application",
    "fireside_media.application",
)


def register_services() -> None:
    """Import application services before resolving annotated service dependencies."""
    import importlib

    for name in SERVICE_PACKAGES:
        importlib.import_module(name)


def _bind_play_defaults(container: ApplicationContainer) -> None:
    from fireside_play.config import PlayConfig
    from fireside_play.domain.rules import Dice, SystemDice

    container.bind_instance(Dice, SystemDice())
    container.bind_instance(PlayConfig, PlayConfig())


def install(container: ApplicationContainer, repos: SqlRepositories) -> None:
    """Register repository, transaction, clock and event dependencies."""
    from fireside_world.domain.media_references import ContainerMediaReferences

    container.bind_instance(ContainerMediaReferences, repos.media_assets)
    bound: dict[type, str] = {}
    for aggregate in _aggregates():
        container.bind_instance(aggregate, repos)
        for attr, proto in repository_protocols(aggregate).items():
            prev = bound.get(proto)
            if prev is not None and prev != attr:
                raise TypeError(f"Duplicate binding for {proto.__qualname__}: repos.{prev} and repos.{attr}")
            if prev is None:
                container.bind_instance(proto, getattr(repos, attr))
                bound[proto] = attr
    container.bind_instance(Repositories, repos)
    container.bind_instance(SqlRepositories, repos)
    container.bind_instance(EventCollector, repos)
    container.bind_instance(Clock, _ContextClock(repos))
    container.bind_instance(TransactionScope, transaction_scope)
    _bind_play_defaults(container)
    register_services()
    logger.debug("store bindings installed: %d repository protocols", len(bound))


__all__ = ["SERVICE_PACKAGES", "install", "register_services", "repository_protocols"]
