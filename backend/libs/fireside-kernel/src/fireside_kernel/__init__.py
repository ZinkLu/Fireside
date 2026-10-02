"""fireside-kernel：所有后端包共同依赖的最小原语集（design/10-backend/01-kernel.md）。

职责：标识符、时钟、错误、领域事件、文本工具、金额、分页、配置（Dynaconf + YAML + Pydantic）、
上下文、脱敏、Blob 与 UoW 端口。依赖：无 fireside 包。不变式：INV-6（类型化 id）、INV-9（不碰提供方 SDK）。
"""

from fireside_kernel.clock import Clock, FrozenClock, SystemClock, iso, parse_iso
from fireside_kernel.errors import (
    HTTP_STATUS_BY_CODE,
    DomainError,
    ErrorCode,
    Immutable,
    NotFound,
    PreconditionFailed,
    ProviderError,
    ValidationError,
    VisibilityDenied,
)
from fireside_kernel.events import BufferedCollector, DomainEvent, InProcessEventBus
from fireside_kernel.ids import new_id, parse_id
from fireside_kernel.money import UsdMicros, cost_from_tokens
from fireside_kernel.triple import Triple

__all__ = [
    "HTTP_STATUS_BY_CODE",
    "BufferedCollector",
    "Clock",
    "DomainError",
    "DomainEvent",
    "ErrorCode",
    "FrozenClock",
    "Immutable",
    "InProcessEventBus",
    "NotFound",
    "PreconditionFailed",
    "ProviderError",
    "SystemClock",
    "Triple",
    "UsdMicros",
    "ValidationError",
    "VisibilityDenied",
    "cost_from_tokens",
    "iso",
    "new_id",
    "parse_id",
    "parse_iso",
]
