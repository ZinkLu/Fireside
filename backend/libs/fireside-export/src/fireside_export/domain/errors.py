"""export 的错误（10-export.md §4.1 errors.py）。"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fireside_kernel.errors import DomainError, ErrorCode, ValidationError


class ExportFailed(DomainError):
    """``E_EXPORT_FAILED``：构建 / 校验 / 渲染失败（schema 失败是缺陷信号）（details 为开放 JSON）。"""

    def __init__(self, message: str, details: Mapping[str, Any] | None = None, *, renderer: str | None = None) -> None:
        d = dict(details or {})
        if renderer:
            d["renderer"] = renderer
        super().__init__(ErrorCode.E_EXPORT_FAILED, message, d)
        self.renderer = renderer


class UnknownFormat(ValidationError):
    def __init__(self, fmt: str, known: list[str]) -> None:
        super().__init__(f"不认识的导出格式：{fmt}", {"format": fmt, "known": known})
