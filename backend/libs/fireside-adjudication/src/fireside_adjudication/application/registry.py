"""规则引擎登记表：内建 + entry point 组 ``fireside.rules_engines``（12-adjudication.md §3.1）。"""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterable
from importlib import metadata
from typing import cast

from fireside_kernel.errors import ValidationError

from fireside_adjudication.domain.ports import RulesEngine
from fireside_adjudication.engines.generic_d20 import GenericD20Engine

logger = logging.getLogger(__name__)

ENTRY_POINT_GROUP = "fireside.rules_engines"


def _instantiate(obj: object) -> RulesEngine:
    """entry point 可以给引擎类或实例；结构上是否满足 ``RulesEngine`` 由插件保证。"""
    return cast("RulesEngine", obj() if isinstance(obj, type) else obj)


class EngineRegistry:
    def __init__(
        self, engines: Iterable[RulesEngine] = (), *, load_entry_points: bool = True, group: str = ENTRY_POINT_GROUP
    ) -> None:
        self._engines: dict[str, RulesEngine] = {}
        self._lock = threading.Lock()
        self._group = group
        self._ep_loaded = not load_entry_points
        for e in (GenericD20Engine(), *engines):
            self.register(e)

    def register(self, engine: RulesEngine) -> None:
        self._engines[engine.name] = engine
        logger.debug("rules engine registered name=%s", engine.name)

    def _load_entry_points(self) -> None:
        with self._lock:
            if self._ep_loaded:
                return
            self._ep_loaded = True
            try:
                eps = metadata.entry_points(group=self._group)
            except Exception:  # noqa: BLE001
                logger.warning("failed to enumerate entry points group=%s", self._group, exc_info=True)
                return
            for ep in eps:
                try:
                    engine = _instantiate(ep.load())
                    name = getattr(engine, "name", None) or ep.name
                    if name not in self._engines:
                        self._engines[name] = engine
                        logger.info("rules engine loaded from entry point name=%s (%s)", name, ep.value)
                except Exception:  # noqa: BLE001 - 坏插件不影响内建引擎
                    logger.warning("rules engine entry point %s failed to load", ep.name, exc_info=True)

    def get(self, name: str) -> RulesEngine:
        engine = self._engines.get(name)
        if engine is None:
            self._load_entry_points()
            engine = self._engines.get(name)
        if engine is None:
            raise ValidationError("未知的规则引擎", {"engine": name, "available": self.names()})
        return engine

    def names(self) -> list[str]:
        self._load_entry_points()
        return sorted(self._engines)


DEFAULT_ENGINES = EngineRegistry()
