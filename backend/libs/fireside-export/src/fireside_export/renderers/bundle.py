"""bundle：zip = ``document.json`` + ``assets/<sha256>.<ext>``；唯一携带素材字节的格式（30-contracts/03 §7）。"""

from __future__ import annotations

import asyncio
import io
import logging
import zipfile
from typing import ClassVar

from fireside_kernel.blobs import BlobRef

from fireside_export.domain.job import ExportOptions
from fireside_export.domain.ports import Artifact, BlobReader, ExchangeDocument
from fireside_export.domain.tree import RenderTree
from fireside_export.renderers.common import slug
from fireside_export.renderers.json_ import dump_document

logger = logging.getLogger(__name__)


class BundleRenderer:
    format: ClassVar[str] = "bundle"
    mime: ClassVar[str] = "application/zip"
    extension: ClassVar[str] = ".zip"
    is_async: ClassVar[bool] = False
    needs_tree: ClassVar[bool] = False

    def __init__(self, blobs: BlobReader | None = None) -> None:
        self.blobs = blobs  # kernel.BlobStore：read(ref) -> bytes；ref = sha256（在渲染线程里同步读取）

    async def render(self, doc: ExchangeDocument, tree: RenderTree | None, options: ExportOptions) -> Artifact:
        """序列化 / 压缩是 CPU 与阻塞操作：放进线程，不占事件循环。"""
        return await asyncio.to_thread(self.render_sync, doc, tree, options)

    def render_sync(self, doc: ExchangeDocument, tree: RenderTree | None, options: ExportOptions) -> Artifact:
        buf = io.BytesIO()
        written: set[str] = set()
        missing = 0
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("document.json", dump_document(doc))
            for a in doc.get("assets") or ():
                name = str(a.get("filename") or "")
                if not name.startswith("assets/") or name in written:
                    continue
                if self.blobs is None:
                    missing += 1
                    continue
                try:
                    data = self.blobs.read(BlobRef(str(a["sha256"])))
                except Exception:  # noqa: BLE001 - 缺字节不阻塞导出；读取端记为缺字节
                    logger.warning("bundle: blob missing for asset=%s sha=%s", a.get("id"), a.get("sha256"))
                    missing += 1
                    continue
                zf.writestr(name, data)
                written.add(name)
        logger.info("bundle rendered export=%s assets=%d missing=%d", doc.get("id"), len(written), missing)
        title = (
            (doc.get("world") or {}).get("name")
            if doc.get("kind") == "module"
            else (doc.get("channel") or {}).get("title")
        )
        return Artifact(mime=self.mime, filename=f"{slug(str(title or 'export'))}{self.extension}", data=buf.getvalue())
