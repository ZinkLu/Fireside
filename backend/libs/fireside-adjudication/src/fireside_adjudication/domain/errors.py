"""裁定相关错误。"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fireside_kernel.errors import DomainError, ErrorCode, PreconditionFailed


class PermissionMatrixViolation(PreconditionFailed):
    """矩阵 ``adjudication = off``（AC-ADJ-03）；调用方记录并继续。"""

    def __init__(self, message: str = "这种写法没有裁定", details: Mapping[str, Any] | None = None) -> None:
        super().__init__(ErrorCode.E_PERMISSION_MATRIX, message, details)


class AdjudicationFailed(DomainError):
    """引擎抛异常：本次检定不写任何事件。"""

    def __init__(self, message: str = "这次检定没有算出结果", details: Mapping[str, Any] | None = None) -> None:
        super().__init__(ErrorCode.E_INTERNAL, message, details)
