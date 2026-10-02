"""JSON 渲染：交换文档本身（``document.json``）。"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import ClassVar

from fireside_export.domain.job import ExportOptions
from fireside_export.domain.ports import Artifact, ExchangeDocument
from fireside_export.domain.tree import RenderTree
from fireside_export.renderers.common import slug

logger = logging.getLogger(__name__)


def dump_document(doc: ExchangeDocument) -> bytes:
    return (json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=False) + "\n").encode("utf-8")


class JsonRenderer:
    format: ClassVar[str] = "json"
    mime: ClassVar[str] = "application/json"
    extension: ClassVar[str] = ".json"
    is_async: ClassVar[bool] = False
    needs_tree: ClassVar[bool] = False

    async def render(self, doc: ExchangeDocument, tree: RenderTree | None, options: ExportOptions) -> Artifact:
        """序列化 / 压缩是 CPU 与阻塞操作：放进线程，不占事件循环。"""
        return await asyncio.to_thread(self.render_sync, doc, tree, options)

    def render_sync(self, doc: ExchangeDocument, tree: RenderTree | None, options: ExportOptions) -> Artifact:
        data = dump_document(doc)
        name = (
            (doc.get("world") or {}).get("name")
            if doc.get("kind") == "module"
            else (doc.get("channel") or {}).get("title")
        )
        logger.info("json rendered export=%s bytes=%d", doc.get("id"), len(data))
        return Artifact(
            mime=self.mime, filename=f"{slug(str(name or 'export'))}.{doc.get('kind')}{self.extension}", data=data
        )
