"""Provider failures, classified for retries and reporting.

Every failure names the provider it came from. Its message is redacted with the secrets registered in
``fireside_kernel.redaction.Redactor`` and cut to 500 characters, so it can be logged and reported as is.
"""

from __future__ import annotations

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
        self.reason = reason  # request | auth | content_policy


class ProviderUnavailable(ProviderFailure):
    """The provider or its credentials are unavailable."""

    def __init__(self, provider: str, message: str = "", *, reason: str = "unreachable") -> None:
        super().__init__(provider, message)
        self.reason = reason


__all__ = ["ProviderFailure", "ProviderRejected", "ProviderTransient", "ProviderUnavailable"]
