"""Translate provider failures to domain errors."""

from __future__ import annotations

from fireside_kernel.errors import ErrorCode, ProviderError
from fireside_llmkit.errors import ProviderFailure, ProviderTransient, ProviderUnavailable


def to_domain_error(
    exc: ProviderFailure, *, model: str | None = None, label: str = "Text provider", **extra: object
) -> ProviderError:
    """Convert the provider failure to a public error; ``label`` names the kind of provider in the message."""
    if isinstance(exc, ProviderUnavailable):
        return ProviderError(
            ErrorCode.E_PROVIDER_UNAVAILABLE,
            f"{label} unavailable ({exc.provider})",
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
                f"{label} unavailable ({exc.provider})",
                provider=exc.provider,
                model=model,
                reason=reason,
                **extra,
            )
        return ProviderError(
            ErrorCode.E_PROVIDER_REJECTED,
            f"{label} rejected the request ({exc.provider}, {exc.status})",
            provider=exc.provider,
            model=model,
            status=exc.status,
            reason="rate_limited" if exc.status == 429 else "server_error",
            provider_message=exc.message,
            **extra,
        )
    reason = getattr(exc, "reason", "request")
    message = f"{label} rejected the request ({exc.provider})"
    if exc.message:
        message = f"{message}: {exc.message}"
    return ProviderError(
        ErrorCode.E_PROVIDER_REJECTED,
        "The provider rejected the request" if reason == "content_policy" else message,
        provider=exc.provider,
        model=model,
        status=exc.status,
        reason=reason,
        provider_message=exc.message,
        **extra,
    )
