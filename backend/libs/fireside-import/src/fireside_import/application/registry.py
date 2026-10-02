"""ImporterRegistry：内建 + entry point ``fireside.importers``（11-import.md §3.1 Importer 扩展点）。"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from importlib.metadata import entry_points
from typing import Any, cast

from fireside_channel.domain.ports import ActCastProvider, EntityProbe
from fireside_kernel.errors import ValidationError

from fireside_import.application.runner import Steppable
from fireside_import.domain.ports import ActRecordWriter, Extractor

logger = logging.getLogger(__name__)

ENTRY_POINT_GROUP = "fireside.importers"


class ImporterRegistry:
    def __init__(self) -> None:
        self._by_kind: dict[str, Steppable] = {}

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

    def load_entry_points(self, **factory_kwargs: Any) -> int:  # noqa: ANN401 - 透传给第三方导入器的构造参数
        n = 0
        for ep in entry_points(group=ENTRY_POINT_GROUP):
            try:
                obj: Any = ep.load()  # 第三方导入器：类或实例，形状由 Steppable 约定
                self.register(obj(**factory_kwargs) if isinstance(obj, type) else obj)
                n += 1
            except Exception:  # noqa: BLE001 - 第三方导入器坏了不影响内建
                logger.exception("failed to load importer entry point %s", ep.name)
        return n

    @classmethod
    def default(
        cls,
        *,
        extractor: Extractor,
        record_writer: ActRecordWriter | None = None,
        cast_provider: ActCastProvider | None = None,
        probe: EntityProbe | None = None,
        load_entry_points: bool = True,
    ) -> ImporterRegistry:
        from fireside_import.application.rulebook import RulebookImporter
        from fireside_import.application.script import ScriptImporter

        reg = cls()
        reg.register(RulebookImporter(extractor))
        if record_writer is not None and cast_provider is not None and probe is not None:
            reg.register(
                ScriptImporter(extractor, record_writer=record_writer, cast_provider=cast_provider, probe=probe)
            )
        else:
            logger.info("script importer not registered (record_writer / cast_provider / probe not provided)")
        if load_entry_points:
            reg.load_entry_points()
        return reg
