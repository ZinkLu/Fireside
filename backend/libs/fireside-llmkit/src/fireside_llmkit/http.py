"""HTTP clients for provider endpoints: error responses and transport failures classified as provider failures."""

from __future__ import annotations

import logging
from collections.abc import Callable
from email.utils import parsedate_to_datetime
from typing import Any, TypeVar

import httpx

from fireside_llmkit.errors import ProviderRejected, ProviderTransient, ProviderUnavailable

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


def error_message(resp: httpx.Response) -> str:
    try:
        data = resp.json()
    except ValueError:
        return resp.text[:300]
    if isinstance(data, dict):
        err = data.get("error", data)
        if isinstance(err, dict):
            return str(err.get("message") or err.get("type") or err)[:300]
        if isinstance(err, str):
            return err[:300]
        detail = data.get("detail") or data.get("message")
        if detail:
            return str(detail)[:300]
    return str(data)[:300]


def raise_for_status(resp: httpx.Response, provider: str) -> None:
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


def guarded(provider: str, fn: Callable[[], T]) -> T:
    """Classify exceptions raised by the HTTP client."""
    try:
        return fn()
    except httpx.TimeoutException as exc:
        logger.warning("provider %s timed out: %s", provider, type(exc).__name__)
        raise ProviderTransient(provider, "timeout", kind="timeout") from exc
    except (httpx.ConnectError, httpx.RemoteProtocolError, httpx.ReadError, httpx.WriteError) as exc:
        logger.warning("provider %s unreachable: %s", provider, type(exc).__name__)
        raise ProviderTransient(provider, "unreachable", kind="unreachable") from exc
    except httpx.HTTPError as exc:  # Other transport errors.
        logger.warning("provider %s http error: %s", provider, type(exc).__name__)
        raise ProviderUnavailable(provider, str(exc), reason="unreachable") from exc


def make_client(
    base_url: str,
    *,
    timeout_s: float,
    transport: httpx.BaseTransport | None = None,
    headers: dict[str, Any] | None = None,
) -> httpx.Client:
    return httpx.Client(base_url=base_url, timeout=timeout_s, transport=transport, headers=headers or {})
