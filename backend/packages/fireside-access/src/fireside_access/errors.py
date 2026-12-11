"""Access control errors."""

from __future__ import annotations

from collections.abc import Mapping

from fireside_kernel.errors import DomainError, ErrorCode


class AuthRequired(DomainError):
    def __init__(self, message: str = "Sign in first", details: Mapping[str, object] | None = None) -> None:
        super().__init__(ErrorCode.E_AUTH_REQUIRED, message, details)
