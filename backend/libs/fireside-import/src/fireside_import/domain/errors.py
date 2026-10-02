"""import 的错误构造。"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fireside_kernel.errors import DomainError, ErrorCode


def invalid(message: str, details: Mapping[str, Any] | None = None) -> DomainError:
    return DomainError(ErrorCode.E_IMPORT_INVALID, message, details)


def policy(message: str, details: Mapping[str, Any] | None = None) -> DomainError:
    return DomainError(ErrorCode.E_IMPORT_POLICY, message, details)


def too_large(limit_mb: int, size: int) -> DomainError:
    return DomainError(
        ErrorCode.E_PAYLOAD_TOO_LARGE, f"文件超过 {limit_mb} MB 的上限", {"limit_mb": limit_mb, "size_bytes": size}
    )
