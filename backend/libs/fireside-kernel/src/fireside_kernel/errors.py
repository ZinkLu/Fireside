"""Application errors and their public HTTP status codes."""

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
    E_IMMUTABLE = "E_IMMUTABLE"
    E_AUTHORING_CONFLICT = "E_AUTHORING_CONFLICT"
    E_GAME_NOT_ACTIVE = "E_GAME_NOT_ACTIVE"
    E_NOT_YOUR_TURN = "E_NOT_YOUR_TURN"
    E_SEAT_IN_USE = "E_SEAT_IN_USE"
    E_MODULE_IN_USE = "E_MODULE_IN_USE"
    E_PROVIDER_UNAVAILABLE = "E_PROVIDER_UNAVAILABLE"
    E_PROVIDER_REJECTED = "E_PROVIDER_REJECTED"
    E_MODEL_OUTPUT_INVALID = "E_MODEL_OUTPUT_INVALID"
    E_BUDGET_EXCEEDED = "E_BUDGET_EXCEEDED"
    E_INTERRUPTED = "E_INTERRUPTED"
    E_CANCELLED = "E_CANCELLED"
    E_STORAGE_LOCKED = "E_STORAGE_LOCKED"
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
    ErrorCode.E_IMMUTABLE: 409,
    ErrorCode.E_AUTHORING_CONFLICT: 409,
    ErrorCode.E_GAME_NOT_ACTIVE: 409,
    ErrorCode.E_NOT_YOUR_TURN: 409,
    ErrorCode.E_SEAT_IN_USE: 409,
    ErrorCode.E_MODULE_IN_USE: 409,
    ErrorCode.E_PROVIDER_UNAVAILABLE: 503,
    ErrorCode.E_PROVIDER_REJECTED: 502,
    ErrorCode.E_MODEL_OUTPUT_INVALID: 502,
    ErrorCode.E_BUDGET_EXCEEDED: 409,
    ErrorCode.E_INTERRUPTED: 409,
    ErrorCode.E_CANCELLED: 409,
    ErrorCode.E_STORAGE_LOCKED: 409,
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
    """Application error with stable code and JSON-serializable details."""

    def __init__(self, code: ErrorCode, message: str = "", details: Mapping[str, Any] | None = None) -> None:
        super().__init__(message or code.value)
        self.code = code
        self.message = message or code.value
        self.details: dict[str, Any] = dict(details or {})

    @property
    def http_status(self) -> int:
        return HTTP_STATUS_BY_CODE[self.code]

    @override
    def __repr__(self) -> str:  # pragma: no cover - Diagnostic representation.
        return f"{type(self).__name__}({self.code.value}, {self.message!r}, {self.details!r})"


_RESOURCE_LABELS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "agent_trace": "Agent traces",
        "binding": "Media binding",
        "entity": "Document",
        "game": "Game",
        "game_event": "Event",
        "invite": "Invitation",
        "knowledge": "Knowledge entry",
        "media": "Media asset",
        "module": "Module",
        "module_version": "Module version",
        "sample": "Sample",
        "seat": "Seat",
        "task": "Task",
        "world": "World",
    }
)


class NotFound(DomainError):
    def __init__(self, resource: str, id: str | None = None, message: str = "") -> None:
        label = _RESOURCE_LABELS.get(resource, "Resource")
        target = f"{label} does not exist" if id is None else f"{label} not found: {id}"
        super().__init__(
            ErrorCode.E_NOT_FOUND,
            message or target,
            {"resource": resource, "id": id},
        )


class ValidationError(DomainError):
    def __init__(self, message: str, details: Mapping[str, Any] | None = None) -> None:
        super().__init__(ErrorCode.E_VALIDATION, message, details)


class PreconditionFailed(DomainError):
    """A request conflicts with a precondition."""

    def __init__(self, code: ErrorCode, message: str = "", details: Mapping[str, Any] | None = None) -> None:
        super().__init__(code, message, details)


class VisibilityDenied(DomainError):
    def __init__(self, message: str = "You cannot view this content", details: Mapping[str, Any] | None = None) -> None:
        super().__init__(ErrorCode.E_VISIBILITY_DENIED, message, details)


class ProviderError(DomainError):
    """A model provider failed to fulfill the request."""

    def __init__(self, code: ErrorCode, message: str = "", provider: str | None = None, **details: object) -> None:
        super().__init__(code, message, {"provider": provider, **details})
        self.provider = provider


class Immutable(DomainError):
    def __init__(self, message: str = "This content is immutable", details: Mapping[str, Any] | None = None) -> None:
        super().__init__(ErrorCode.E_IMMUTABLE, message, details)
