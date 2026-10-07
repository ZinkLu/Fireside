"""可选 PDF 文本解析；调用方通过 asyncio.to_thread 执行。"""

from __future__ import annotations

import io
import logging

from fireside_import.domain.errors import invalid

logger = logging.getLogger(__name__)


class PypdfTextExtractor:
    max_pages: int = 1000
    max_content_bytes: int = 32 * 1024 * 1024
    max_text_chars: int = 10_000_000

    def extract(self, data: bytes) -> str:  # noqa: C901 - 解析边界集中处理策略与第三方异常
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise invalid("PDF 导入需要安装 fireside[pdf-import]") from exc
        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted and not reader.decrypt(""):
                raise invalid("请先解除 PDF 密码保护，再导入")
            if len(reader.pages) > self.max_pages:
                raise invalid("PDF 页数过多，请分段导入")
            sections: list[str] = []
            total = 0
            content_bytes = 0
            for page in reader.pages:
                contents = page.get_contents()
                if contents is not None:
                    content_bytes += len(contents.get_data())
                    if content_bytes > self.max_content_bytes:
                        raise invalid("PDF 解压后的内容过大，请分段导入")
                section = page.extract_text() or ""
                total += len(section)
                if total > self.max_text_chars:
                    raise invalid("PDF 文字过多，请分段导入")
                sections.append(section)
            text = "\n\n".join(sections)
        except Exception as exc:  # noqa: BLE001 - 第三方解析错误在边界转成领域错误
            from fireside_kernel.errors import DomainError

            if isinstance(exc, DomainError):
                raise
            logger.warning("PDF text extraction failed: %s", type(exc).__name__)
            raise invalid("无法读取这份 PDF，请先转成文本或 Markdown") from exc
        if not text.strip():
            raise invalid("PDF 没有可提取的文字；扫描件请先识别文字，再导入")
        return text
