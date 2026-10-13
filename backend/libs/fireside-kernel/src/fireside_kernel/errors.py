"""错误码与领域异常（30-contracts/04-errors.md，10-backend/01-kernel.md §4.3）。

``ErrorCode`` 与 ``HTTP_STATUS_BY_CODE`` 是纯数据，放在 kernel 以便一处比对登记表；server 只消费。
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Final, override


class ErrorCode(StrEnum):
    E_VALIDATION = "E_VALIDATION"
    E_NOT_FOUND = "E_NOT_FOUND"
    E_VISIBILITY_DENIED = "E_VISIBILITY_DENIED"
    E_AUTH_REQUIRED = "E_AUTH_REQUIRED"
    E_ACT_NOT_DRAFT = "E_ACT_NOT_DRAFT"
    E_ACT_NOT_COMMITTED = "E_ACT_NOT_COMMITTED"
    E_IMMUTABLE = "E_IMMUTABLE"
    E_TIP_MOVED = "E_TIP_MOVED"
    E_THEME_CONFLICT = "E_THEME_CONFLICT"
    E_AUTHORING_CONFLICT = "E_AUTHORING_CONFLICT"
    E_DRAFT_EXISTS = "E_DRAFT_EXISTS"
    E_RUN_ACTIVE = "E_RUN_ACTIVE"
    E_RUN_NOT_AWAITING = "E_RUN_NOT_AWAITING"
    E_SUMMARY_REQUIRED = "E_SUMMARY_REQUIRED"
    E_PERMISSION_MATRIX = "E_PERMISSION_MATRIX"
    E_PARALLEL_LIMIT = "E_PARALLEL_LIMIT"
    E_SEAT_IN_USE = "E_SEAT_IN_USE"
    E_CANDIDATE_DECIDED = "E_CANDIDATE_DECIDED"
    E_CONFLICT_RESOLVED = "E_CONFLICT_RESOLVED"
    E_FACT_NOT_CHANNEL_LAYER = "E_FACT_NOT_CHANNEL_LAYER"
    E_PROVIDER_UNAVAILABLE = "E_PROVIDER_UNAVAILABLE"
    E_PROVIDER_REJECTED = "E_PROVIDER_REJECTED"
    E_MODEL_OUTPUT_INVALID = "E_MODEL_OUTPUT_INVALID"
    E_BUDGET_EXCEEDED = "E_BUDGET_EXCEEDED"
    E_INTERRUPTED = "E_INTERRUPTED"
    E_CANCELLED = "E_CANCELLED"
    E_IMPORT_POLICY = "E_IMPORT_POLICY"
    E_IMPORT_INVALID = "E_IMPORT_INVALID"
    E_EXPORT_FAILED = "E_EXPORT_FAILED"
    E_EXPORT_ACTIVE = "E_EXPORT_ACTIVE"
    E_STORAGE_LOCKED = "E_STORAGE_LOCKED"
    E_PUBLICATION_DUPLICATE = "E_PUBLICATION_DUPLICATE"
    E_PUBLICATION_WITHDRAWN = "E_PUBLICATION_WITHDRAWN"
    E_WORLD_IN_USE = "E_WORLD_IN_USE"
    E_PAYLOAD_TOO_LARGE = "E_PAYLOAD_TOO_LARGE"
    E_MEDIA_UNSUPPORTED = "E_MEDIA_UNSUPPORTED"
    E_MEDIA_IN_USE = "E_MEDIA_IN_USE"
    E_MEDIA_POLICY = "E_MEDIA_POLICY"
    E_MEDIA_CONTENT_MISSING = "E_MEDIA_CONTENT_MISSING"
    E_INTERNAL = "E_INTERNAL"


HTTP_STATUS_BY_CODE: Final[Mapping[ErrorCode, int]] = {
    ErrorCode.E_VALIDATION: 400,
    ErrorCode.E_NOT_FOUND: 404,
    ErrorCode.E_VISIBILITY_DENIED: 403,
    ErrorCode.E_AUTH_REQUIRED: 401,
    ErrorCode.E_ACT_NOT_DRAFT: 409,
    ErrorCode.E_ACT_NOT_COMMITTED: 409,
    ErrorCode.E_IMMUTABLE: 409,
    ErrorCode.E_TIP_MOVED: 409,
    ErrorCode.E_THEME_CONFLICT: 409,
    ErrorCode.E_AUTHORING_CONFLICT: 409,
    ErrorCode.E_DRAFT_EXISTS: 409,
    ErrorCode.E_RUN_ACTIVE: 409,
    ErrorCode.E_RUN_NOT_AWAITING: 409,
    ErrorCode.E_SUMMARY_REQUIRED: 409,
    ErrorCode.E_PERMISSION_MATRIX: 409,
    ErrorCode.E_PARALLEL_LIMIT: 409,
    ErrorCode.E_SEAT_IN_USE: 409,
    ErrorCode.E_CANDIDATE_DECIDED: 409,
    ErrorCode.E_CONFLICT_RESOLVED: 409,
    ErrorCode.E_FACT_NOT_CHANNEL_LAYER: 409,
    ErrorCode.E_PROVIDER_UNAVAILABLE: 503,
    ErrorCode.E_PROVIDER_REJECTED: 502,
    ErrorCode.E_MODEL_OUTPUT_INVALID: 502,
    ErrorCode.E_BUDGET_EXCEEDED: 409,
    ErrorCode.E_INTERRUPTED: 409,
    ErrorCode.E_CANCELLED: 409,
    ErrorCode.E_IMPORT_POLICY: 403,
    ErrorCode.E_IMPORT_INVALID: 400,
    ErrorCode.E_EXPORT_FAILED: 500,
    ErrorCode.E_EXPORT_ACTIVE: 409,
    ErrorCode.E_STORAGE_LOCKED: 409,
    ErrorCode.E_PUBLICATION_DUPLICATE: 409,
    ErrorCode.E_PUBLICATION_WITHDRAWN: 409,
    ErrorCode.E_WORLD_IN_USE: 409,
    ErrorCode.E_PAYLOAD_TOO_LARGE: 413,
    ErrorCode.E_MEDIA_UNSUPPORTED: 415,
    ErrorCode.E_MEDIA_IN_USE: 409,
    ErrorCode.E_MEDIA_POLICY: 403,
    ErrorCode.E_MEDIA_CONTENT_MISSING: 404,
    ErrorCode.E_INTERNAL: 500,
}

if set(HTTP_STATUS_BY_CODE) != set(ErrorCode):
    raise RuntimeError("HTTP_STATUS_BY_CODE must cover every ErrorCode")


class DomainError(Exception):
    """所有领域错误的基类。``details`` 必须可 JSON 序列化。"""

    def __init__(self, code: ErrorCode, message: str = "", details: Mapping[str, Any] | None = None) -> None:
        super().__init__(message or code.value)
        self.code = code
        self.message = message or code.value
        self.details: dict[str, Any] = dict(details or {})

    @property
    def http_status(self) -> int:
        return HTTP_STATUS_BY_CODE[self.code]

    @override
    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return f"{type(self).__name__}({self.code.value}, {self.message!r}, {self.details!r})"


#: NotFound 默认文案用的资源中文名（06-glossary.md 用户可见列）；未登记的资源回退为通用文案，
#: 原始英文 resource 始终保留在 details 里供排查。
_RESOURCE_LABELS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "act": "幕",
        "agent_profile": "角色档案",
        "agent_trace": "调用记录",
        "annotation": "伏笔",
        "binding": "素材绑定",
        "branch": "故事线",
        "candidate": "设定候选",
        "channel": "剧本",
        "conflict": "设定冲突",
        "entity": "人物或事物",
        "event": "发生的事",
        "export": "导出任务",
        "fact": "设定",
        "generation": "生成任务",
        "import": "导入任务",
        "invite": "邀请",
        "media": "素材",
        "reminder": "提醒",
        "run": "推演",
        "sample": "示例",
        "seat": "席位",
        "style_preset": "画风",
        "sub_channel": "子频道",
        "task": "任务",
        "theme_template": "主题模板",
        "timeline": "时间线",
        "work": "作品",
        "work_version": "作品版本",
        "world": "世界",
    }
)


class NotFound(DomainError):
    def __init__(self, resource: str, id: str | None = None, message: str = "") -> None:
        label = _RESOURCE_LABELS.get(resource, "这项内容")
        target = f"{label}不存在" if id is None else f"{label}不存在：{id}"
        super().__init__(
            ErrorCode.E_NOT_FOUND,
            message or target,
            {"resource": resource, "id": id},
        )


class ValidationError(DomainError):
    def __init__(self, message: str, details: Mapping[str, Any] | None = None) -> None:
        super().__init__(ErrorCode.E_VALIDATION, message, details)


class PreconditionFailed(DomainError):
    """所有 409 族前置条件失败。"""

    def __init__(self, code: ErrorCode, message: str = "", details: Mapping[str, Any] | None = None) -> None:
        super().__init__(code, message, details)


class VisibilityDenied(DomainError):
    def __init__(self, message: str = "这个视角看不到该内容", details: Mapping[str, Any] | None = None) -> None:
        super().__init__(ErrorCode.E_VISIBILITY_DENIED, message, details)


class ProviderError(DomainError):
    """提供方相关错误：``E_PROVIDER_UNAVAILABLE`` / ``E_PROVIDER_REJECTED`` / ``E_MODEL_OUTPUT_INVALID``。"""

    def __init__(self, code: ErrorCode, message: str = "", provider: str | None = None, **details: object) -> None:
        super().__init__(code, message, {"provider": provider, **details})
        self.provider = provider


class Immutable(DomainError):
    def __init__(self, message: str = "定稿内容不可改写", details: Mapping[str, Any] | None = None) -> None:
        super().__init__(ErrorCode.E_IMMUTABLE, message, details)
