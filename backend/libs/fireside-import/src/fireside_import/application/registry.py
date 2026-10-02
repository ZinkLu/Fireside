"""ImporterRegistry：内建 + entry point ``fireside.importers``（11-import.md §3.1 Importer 扩展点）。"""

from __future__ import annotations

import logging
from importlib.metadata import entry_points
from typing import Any

from fireside_kernel.errors import ValidationError

logger = logging.getLogger(__name__)

ENTRY_POINT_GROUP = "fireside.importers"


class ImporterRegistry:
    def __init__(self) -> None:
        self._by_kind: dict[str, Any] = {}

    def register(self, importer: Any, kind: str | None = None) -> None:
        k = kind or getattr(importer, "kind", None)
        if not k:
            raise ValueError("importer needs a kind")
        if k in self._by_kind:
            logger.warning("importer for kind %s replaced by %s", k, type(importer).__name__)
        self._by_kind[k] = importer
        logger.debug("importer registered kind=%s cls=%s", k, type(importer).__name__)

    def get(self, kind: str) -> Any:
        imp = self._by_kind.get(kind)
        if imp is None:
            raise ValidationError(f"不认识的导入类型：{kind}", {"kind": kind, "known": self.kinds()})
        return imp

    def kinds(self) -> list[str]:
        return sorted(self._by_kind)

    def for_filename(self, filename: str) -> list[str]:
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        return [k for k, imp in self._by_kind.items() if ext in getattr(imp, "accepts", ())]

    def load_entry_points(self, **factory_kwargs: Any) -> int:
        n = 0
        for ep in entry_points(group=ENTRY_POINT_GROUP):
            try:
                obj = ep.load()
                self.register(obj(**factory_kwargs) if isinstance(obj, type) else obj)
                n += 1
            except Exception:  # noqa: BLE001 - 第三方导入器坏了不影响内建
                logger.exception("failed to load importer entry point %s", ep.name)
        return n

    @classmethod
    def default(
        cls,
        *,
        extractor: Any,
        record_writer: Any | None = None,
        cast_provider_factory: Any | None = None,
        probe_factory: Any | None = None,
        load_entry_points: bool = True,
    ) -> ImporterRegistry:
        from fireside_import.application.rulebook import RulebookImporter
        from fireside_import.application.script import ScriptImporter

        reg = cls()
        reg.register(RulebookImporter(extractor))
        if record_writer is not None and cast_provider_factory is not None and probe_factory is not None:
            reg.register(
                ScriptImporter(
                    extractor,
                    record_writer=record_writer,
                    cast_provider_factory=cast_provider_factory,
                    probe_factory=probe_factory,
                )
            )
        if load_entry_points:
            reg.load_entry_points()
        return reg
