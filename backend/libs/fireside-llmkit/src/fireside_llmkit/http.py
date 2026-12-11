"""HTTP clients for provider endpoints: error responses and transport failures classified as provider failures."""

from __future__ import annotations

import logging
from collections.abc import Callable
from email.utils import parsedate_to_datetime
from typing import Any, TypeVar

import httpx
import httpx2

from fireside_llmkit.errors import ProviderFailure, ProviderRejected, ProviderTransient, ProviderUnavailable

logger = logging.getLogger(__name__)

T = TypeVar("T")

TRANSIENT_STATUS = frozenset({408, 409, 425, 429})
CONTENT_POLICY_MARKERS = ("content_policy", "content policy", "safety", "moderation", "nsfw", "content_filter")


def parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    value = value.strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        from datetime import UTC, datetime

        dt = parsedate_to_datetime(value)
        return max(0.0, (dt - datetime.now(UTC)).total_seconds())
    except (TypeError, ValueError):
        return None


def error_message(resp: httpx.Response | httpx2.Response) -> str:
    try:
        data = resp.json()
    except ValueError:
        return resp.text[:300]
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            return str(err.get("message") or err.get("type") or err)[:300]
        if isinstance(err, str):
            return err[:300]
        # FastAPI-style bodies: {"detail": "..."}, {"detail": {"message": ...}} or a list of validation errors.
        detail = data.get("detail") or data.get("message")
        if isinstance(detail, dict):
            return str(detail.get("message") or detail.get("error_type") or detail.get("type") or detail)[:300]
        if isinstance(detail, list):
            found = [str(item.get("msg") or item.get("message")) for item in detail if isinstance(item, dict)]
            messages = [text for text in found if text != "None"]
            if messages:
                return "; ".join(messages)[:300]
        if detail:
            return str(detail)[:300]
        if data.get("type"):
            return str(data["type"])[:300]
    return str(data)[:300]


def raise_for_status(resp: httpx.Response | httpx2.Response, provider: str) -> None:
    """Translate an error response into a provider failure."""
    status = resp.status_code
    if 200 <= status < 300:
        return
    msg = error_message(resp)
    if status in TRANSIENT_STATUS or status >= 500:
        retry_after = parse_retry_after(resp.headers.get("retry-after"))
        logger.warning("provider %s transient http %s (retry_after=%s)", provider, status, retry_after)
        raise ProviderTransient(provider, msg, status=status, retry_after_s=retry_after)
    lowered = msg.lower()
    if any(m in lowered for m in CONTENT_POLICY_MARKERS):
        reason = "content_policy"
    elif status in (401, 403):
        reason = "auth"
    else:
        reason = "request"
    logger.warning("provider %s rejected request: http %s reason=%s", provider, status, reason)
    raise ProviderRejected(provider, msg, status=status, reason=reason)


def transport_failure(provider: str, exc: httpx.HTTPError | httpx2.HTTPError) -> ProviderFailure:
    """Classify an HTTP client exception: timeouts and broken connections are transient, the rest unavailable."""
    if isinstance(exc, httpx.TimeoutException | httpx2.TimeoutException):
        logger.warning("provider %s timed out: %s", provider, type(exc).__name__)
        return ProviderTransient(provider, "timeout", kind="timeout")
    if isinstance(
        exc,
        (
            httpx.ConnectError,
            httpx.RemoteProtocolError,
            httpx.ReadError,
            httpx.WriteError,
            httpx2.ConnectError,
            httpx2.RemoteProtocolError,
            httpx2.ReadError,
            httpx2.WriteError,
        ),
    ):
        logger.warning("provider %s unreachable: %s", provider, type(exc).__name__)
        return ProviderTransient(provider, "unreachable", kind="unreachable")
    logger.warning("provider %s http error: %s", provider, type(exc).__name__)
    return ProviderUnavailable(provider, str(exc), reason="unreachable")


def guarded(provider: str, fn: Callable[[], T]) -> T:
    """Classify exceptions raised by the HTTP client."""
    try:
        return fn()
    except httpx.HTTPError as exc:
        raise transport_failure(provider, exc) from exc


def make_client(
    base_url: str,
    *,
    timeout_s: float,
    transport: httpx.BaseTransport | None = None,
    headers: dict[str, Any] | None = None,
) -> httpx.Client:
    return httpx.Client(base_url=base_url, timeout=timeout_s, transport=transport, headers=headers or {})
