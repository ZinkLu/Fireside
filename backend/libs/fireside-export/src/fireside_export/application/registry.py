"""渲染器注册表：内建 + entry point ``fireside.renderers``（10-export.md §3.2）。"""

from __future__ import annotations

import logging
from importlib.metadata import entry_points

from fireside_export.domain.errors import UnknownFormat
from fireside_export.domain.ports import BlobReader, Renderer
from fireside_export.renderers import (
    BundleRenderer,
    FoundryRenderer,
    HtmlRenderer,
    JsonRenderer,
    MarkdownRenderer,
    PdfRenderer,
)

logger = logging.getLogger(__name__)

ENTRY_POINT_GROUP = "fireside.renderers"


class RendererRegistry:
    def __init__(self, renderers: list[Renderer] | None = None) -> None:
        self._by_format: dict[str, Renderer] = {}
        for r in renderers or ():
            self.register(r)

    def register(self, renderer: Renderer) -> None:
        if renderer.format in self._by_format:
            logger.warning("renderer for format %s replaced by %s", renderer.format, type(renderer).__name__)
        self._by_format[renderer.format] = renderer
        logger.debug("renderer registered format=%s cls=%s", renderer.format, type(renderer).__name__)

    def get(self, fmt: str) -> Renderer:
        r = self._by_format.get(fmt)
        if r is None:
            raise UnknownFormat(fmt, self.formats())
        return r

    def formats(self) -> list[str]:
        return sorted(self._by_format)

    def load_entry_points(self) -> int:
        n = 0
        for ep in entry_points(group=ENTRY_POINT_GROUP):
            try:
                obj: object = ep.load()
                renderer: Renderer = obj() if isinstance(obj, type) else obj  # pyrefly: ignore[bad-assignment]
                self.register(renderer)
                n += 1
            except Exception:  # noqa: BLE001 - 第三方渲染器坏了不能拖垮启动
                logger.exception("failed to load renderer entry point %s", ep.name)
        if n:
            logger.info("loaded %d renderer(s) from entry points", n)
        return n

    @classmethod
    def default(cls, *, blobs: BlobReader | None = None, load_entry_points: bool = True) -> RendererRegistry:
        reg = cls(
            [
                JsonRenderer(),
                BundleRenderer(blobs),
                MarkdownRenderer(),
                HtmlRenderer(),
                PdfRenderer(),
                FoundryRenderer(),
            ]
        )
        if load_entry_points:
            reg.load_entry_points()
        return reg
