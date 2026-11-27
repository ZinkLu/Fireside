"""Bind the SQL repositories, kernel services and play defaults that business services depend on."""

from __future__ import annotations

import importlib
import inspect
import logging
import pkgutil
from datetime import datetime
from typing import TYPE_CHECKING, get_type_hints

from fireside_kernel.blobs import BlobReferenceRepository
from fireside_kernel.clock import Clock
from fireside_kernel.events import EventCollector
from fireside_kernel.repositories import Repositories, TransactionScope

import fireside.store.repos
from fireside.play.config import PlayConfig
from fireside.play.dice import Dice, SystemDice
from fireside.store.orm.transaction import transaction_scope
from fireside.store.repositories import SqlRepositories

if TYPE_CHECKING:
    from fireside_ioc import ApplicationContainer

logger = logging.getLogger(__name__)

#: Handle these SqlRepositories members separately from repository bindings.
_KERNEL_MEMBERS = frozenset({"clock", "collect"})


class _ContextClock:
    """Read the current database clock through the repository context."""

    def __init__(self, repos: SqlRepositories) -> None:
        self._repos = repos

    def now(self) -> datetime:
        return self._repos.clock.now()


def _repository_namespace() -> dict[str, object]:
    """Names visible to the SqlRepositories annotations, which import their classes only for type checking."""
    namespace: dict[str, object] = {}
    for info in pkgutil.iter_modules(fireside.store.repos.__path__, "fireside.store.repos."):
        namespace.update(vars(importlib.import_module(info.name)))
    return namespace


def repository_types() -> dict[str, type]:
    """Map each SqlRepositories member to the concrete repository class it returns."""
    namespace = _repository_namespace()
    out: dict[str, type] = {}
    for name, member in vars(SqlRepositories).items():
        getter = getattr(member, "fget", None) or getattr(member, "func", None)
        if name in _KERNEL_MEMBERS or getter is None:
            continue
        repo_type = get_type_hints(getter, localns=namespace).get("return")
        if not inspect.isclass(repo_type):
            raise TypeError(f"SqlRepositories.{name} must return a class, got {repo_type!r}")
        out[name] = repo_type
    return out


#: Import service packages to register their service classes with IoC.
SERVICE_PACKAGES = (
    "fireside.authoring.service",
    "fireside.world.service",
    "fireside.rule.service",
    "fireside.module.service",
    "fireside.play.service",
    "fireside.access.service",
    "fireside.agents.service",
    "fireside.media.service",
    "fireside.samples.service",
)


def register_services() -> None:
    """Import business services before resolving annotated service dependencies."""
    for name in SERVICE_PACKAGES:
        importlib.import_module(name)


def install(container: ApplicationContainer, repos: SqlRepositories) -> None:
    """Register repository, transaction, clock, event and play dependencies."""
    bound: dict[type, str] = {}
    for attr, repo_type in repository_types().items():
        prev = bound.get(repo_type)
        if prev is not None:
            raise TypeError(f"Duplicate binding for {repo_type.__qualname__}: repos.{prev} and repos.{attr}")
        container.bind_instance(repo_type, getattr(repos, attr))
        bound[repo_type] = attr
    container.bind_instance(BlobReferenceRepository, repos.blob_references)
    container.bind_instance(Repositories, repos)
    container.bind_instance(SqlRepositories, repos)
    container.bind_instance(EventCollector, repos)
    container.bind_instance(Clock, _ContextClock(repos))
    container.bind_instance(TransactionScope, transaction_scope)
    container.bind_instance(Dice, SystemDice())
    container.bind_instance(PlayConfig, PlayConfig())
    register_services()
    logger.debug("bindings installed: %d repositories", len(bound))


__all__ = ["SERVICE_PACKAGES", "install", "register_services", "repository_types"]
