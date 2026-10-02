"""PDF：经 HtmlRenderer → weasyprint（可选依赖 ``fireside[pdf]``）。缺依赖 → E_EXPORT_FAILED 并附建议。"""

from __future__ import annotations

import asyncio
import importlib
import logging
from typing import ClassVar

from fireside_export.domain.errors import ExportFailed
from fireside_export.domain.job import ExportOptions
from fireside_export.domain.ports import Artifact, ExchangeDocument
from fireside_export.domain.tree import RenderTree
from fireside_export.renderers.common import slug
from fireside_export.renderers.html import render_html

logger = logging.getLogger(__name__)

PDF_HINT = "生成 PDF 需要安装 fireside[pdf]；也可以打开预览，用浏览器的打印功能存为 PDF。"


class PdfRenderer:
    format: ClassVar[str] = "pdf"
    mime: ClassVar[str] = "application/pdf"
    extension: ClassVar[str] = ".pdf"
    is_async: ClassVar[bool] = True
    needs_tree: ClassVar[bool] = True

    async def render(self, doc: ExchangeDocument, tree: RenderTree | None, options: ExportOptions) -> Artifact:
        """序列化 / 压缩是 CPU 与阻塞操作：放进线程，不占事件循环。"""
        return await asyncio.to_thread(self.render_sync, doc, tree, options)

    def render_sync(self, doc: ExchangeDocument, tree: RenderTree | None, options: ExportOptions) -> Artifact:
        if tree is None:
            raise ValueError(f"{self.format} renderer needs a render tree")
        try:
            weasyprint = importlib.import_module("weasyprint")
        except Exception as exc:  # noqa: BLE001 - ImportError 或其本机库缺失（OSError）
            logger.warning("pdf renderer unavailable: %s", exc)
            raise ExportFailed(PDF_HINT, {"hint": "pip install 'fireside[pdf]'"}, renderer="pdf") from exc
        html = render_html(tree, options.locale)
        data = weasyprint.HTML(string=html).write_pdf()
        logger.info("pdf rendered export=%s bytes=%d", doc.get("id"), len(data))
        return Artifact(mime=self.mime, filename=f"{slug(tree.title)}{self.extension}", data=data)
