"""Classify provider failures and translate them to domain errors."""

from __future__ import annotations

from fireside_kernel.errors import ErrorCode, ProviderError
from fireside_kernel.redaction import Redactor


class ProviderFailure(Exception):
    """Provider failure with diagnostic metadata."""

    def __init__(self, provider: str, message: str = "", *, status: int | None = None) -> None:
        self.provider = provider
        self.status = status
        self.message = Redactor.redact(message or "")[:500]
        super().__init__(f"{provider}: {self.message}" if self.message else provider)


class ProviderTransient(ProviderFailure):
    """A retryable provider failure."""

    def __init__(
        self,
        provider: str,
        message: str = "",
        *,
        status: int | None = None,
        retry_after_s: float | None = None,
        kind: str = "http",  # http | timeout | unreachable | overload
    ) -> None:
        super().__init__(provider, message, status=status)
        self.retry_after_s = retry_after_s
        self.kind = kind


class ProviderRejected(ProviderFailure):
    """A non-retryable request rejection."""

    def __init__(self, provider: str, message: str = "", *, status: int | None = None, reason: str = "request") -> None:
        super().__init__(provider, message, status=status)
        self.reason = reason


class ProviderUnavailable(ProviderFailure):
    """The provider or its credentials are unavailable."""

    def __init__(self, provider: str, message: str = "", *, reason: str = "unreachable") -> None:
        super().__init__(provider, message)
        self.reason = reason


def to_domain_error(exc: ProviderFailure, *, model: str | None = None, **extra: object) -> ProviderError:
    """Convert the provider failure to a public error."""
    if isinstance(exc, ProviderUnavailable):
        return ProviderError(
            ErrorCode.E_PROVIDER_UNAVAILABLE,
            f"Text provider unavailable ({exc.provider})",
            provider=exc.provider,
            model=model,
            reason=exc.reason,
            **extra,
        )
    if isinstance(exc, ProviderTransient):
        if exc.status is None:
            # Preserve the cause when retries are exhausted.
            reason = {"timeout": "timeout", "overload": "overload"}.get(exc.kind, "unreachable")
            return ProviderError(
                ErrorCode.E_PROVIDER_UNAVAILABLE,
                f"Text provider unavailable ({exc.provider})",
                provider=exc.provider,
                model=model,
                reason=reason,
                **extra,
            )
        return ProviderError(
            ErrorCode.E_PROVIDER_REJECTED,
            f"Text provider rejected the request ({exc.provider}, {exc.status})",
            provider=exc.provider,
            model=model,
            status=exc.status,
            reason="rate_limited" if exc.status == 429 else "server_error",
            provider_message=exc.message,
            **extra,
        )
    reason = getattr(exc, "reason", "request")
    return ProviderError(
        ErrorCode.E_PROVIDER_REJECTED,
        "The provider rejected the request"
        if reason == "content_policy"
        else f"Text provider rejected the request ({exc.provider})",
        provider=exc.provider,
        model=model,
        status=exc.status,
        reason=reason,
        provider_message=exc.message,
        **extra,
    )
