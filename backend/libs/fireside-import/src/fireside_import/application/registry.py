"""ImporterRegistry：内建 + entry point ``fireside.importers``（11-import.md §3.1 Importer 扩展点）。

进程级单例：内建的规则书 / 剧本导入器作为字段注入，构造后自动登记；``config.load_entry_points`` 决定是否加载扩展。
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import field
from importlib.metadata import entry_points
from typing import TYPE_CHECKING, cast

from fireside_ioc import BaseService
from fireside_kernel.errors import ValidationError

from fireside_import.application.runner import Steppable
from fireside_import.config import ImportConfig

if TYPE_CHECKING:
    from fireside_import.application.rulebook import RulebookImporter
    from fireside_import.application.script import ScriptImporter

logger = logging.getLogger(__name__)

ENTRY_POINT_GROUP = "fireside.importers"


class ImporterRegistry(BaseService):
    config: ImportConfig
    rulebook: RulebookImporter
    script: ScriptImporter
    _by_kind: dict[str, Steppable] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.register(self.rulebook, self.rulebook.kind)
        self.register(self.script, self.script.kind)
        if self.config.load_entry_points:
            self.load_entry_points()

    def register(self, importer: Steppable, kind: str | None = None) -> None:
        k: object = kind or getattr(importer, "kind", None)
        if not isinstance(k, str) or not k:
            raise ValueError("importer needs a kind")
        if k in self._by_kind:
            logger.warning("importer for kind %s replaced by %s", k, type(importer).__name__)
        self._by_kind[k] = importer
        logger.debug("importer registered kind=%s cls=%s", k, type(importer).__name__)

    def get(self, kind: str) -> Steppable:
        imp = self._by_kind.get(kind)
        if imp is None:
            raise ValidationError(f"不认识的导入类型：{kind}", {"kind": kind, "known": self.kinds()})
        return imp

    def kinds(self) -> list[str]:
        return sorted(self._by_kind)

    def for_filename(self, filename: str) -> list[str]:
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        out: list[str] = []
        for k, imp in self._by_kind.items():
            accepts: object = getattr(imp, "accepts", ())
            if isinstance(accepts, (set, frozenset, tuple, list)) and ext in cast("Iterable[object]", accepts):  # noqa: UP038
                out.append(k)
        return out

    def load_entry_points(self, **factory_kwargs: object) -> int:
        """第三方导入器：类（以 ``factory_kwargs`` 构造）或实例，形状由 ``Steppable`` 约定。"""
        n = 0
        for ep in entry_points(group=ENTRY_POINT_GROUP):
            try:
                obj: object = ep.load()
                importer = obj(**factory_kwargs) if isinstance(obj, type) else obj
                self.register(cast("Steppable", importer))
                n += 1
            except Exception:  # noqa: BLE001 - 第三方导入器坏了不影响内建
                logger.exception("failed to load importer entry point %s", ep.name)
        return n
