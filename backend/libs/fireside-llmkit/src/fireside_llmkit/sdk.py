"""Provider SDK clients behind pydantic-ai models, and the provider failures their calls raise.

The SDK clients built here never retry on their own (``max_retries=0``): ``classify`` turns what a model request raised
into a provider failure, and the caller decides whether to retry with ``fireside_llmkit.retry``.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, override

import httpx
import httpx2
from pydantic_ai.exceptions import (
    ContentFilterError,
    ModelAPIError,
    ModelHTTPError,
    ModelTimeoutError,
    UnexpectedModelBehavior,
)

from fireside_llmkit.deepseek import deepseek_chat_model, is_deepseek_url
from fireside_llmkit.errors import ProviderFailure, ProviderRejected, ProviderTransient
from fireside_llmkit.http import TRANSIENT_STATUS

if TYPE_CHECKING:
    from pydantic_ai.models.anthropic import AnthropicModel
    from pydantic_ai.models.openai import OpenAIChatModel

# Classify rate limits, overloaded services and HTML error pages wrapped as model output errors.
TRANSIENT_OUTPUT_MARKERS = (
    "insufficient_system_resource",
    "system is busy",
    "server is busy",
    "overloaded",
    "rate limit",
    "too many requests",
    "service unavailable",
    "internal server error",
    "bad gateway",
    "gateway timeout",
    "expected json data",
    "<html",
    "<!doctype",
)


def output_failure(text: str, provider: str) -> ProviderFailure | None:
    """Classify a malformed response that actually contains a provider failure."""
    lowered = text.lower()
    if any(marker in lowered for marker in TRANSIENT_OUTPUT_MARKERS):
        return ProviderTransient(provider, text[:300], kind="overload")
    return None


def classify(exc: BaseException, provider: str) -> ProviderFailure | None:
    """Classify a provider exception for retry and reporting."""
    if isinstance(exc, ProviderFailure):
        return exc
    if isinstance(exc, ContentFilterError):
        return ProviderRejected(provider, str(exc), reason="content_policy")
    if isinstance(exc, UnexpectedModelBehavior):
        return output_failure(str(exc), provider)  # Retry transient provider errors that surfaced as schema errors.
    if isinstance(exc, ModelHTTPError):
        status = exc.status_code
        body = exc.body
        message = json.dumps(body, ensure_ascii=False, default=str) if body is not None else str(exc)
        if status in TRANSIENT_STATUS or status >= 500:
            return ProviderTransient(provider, message, status=status, retry_after_s=exc.retry_after)
        reason = "content_policy" if "content_policy" in message or "safety" in message else "request"
        return ProviderRejected(provider, message, status=status, reason=reason)
    if isinstance(exc, ModelAPIError):
        text = str(exc)
        kind = (
            "timeout"
            if isinstance(exc, ModelTimeoutError) or "timeout" in text.lower() or "timed out" in text.lower()
            else "unreachable"
        )
        return ProviderTransient(provider, text, kind=kind)
    if isinstance(exc, httpx2.TimeoutException | httpx.TimeoutException):
        return ProviderTransient(provider, str(exc), kind="timeout")
    if isinstance(exc, httpx2.TransportError | httpx.TransportError):
        return ProviderTransient(provider, str(exc), kind="unreachable")
    return None


class SyncTransportBridge(httpx2.AsyncBaseTransport):
    """Bridge synchronous mock transports into the asynchronous SDK."""

    def __init__(self, transport: httpx.BaseTransport) -> None:
        self.transport = transport

    @override
    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        body = await request.aread()
        req = httpx.Request(request.method, str(request.url), headers=list(request.headers.raw), content=body)
        try:
            resp = self.transport.handle_request(req)
        except httpx.TimeoutException as exc:
            raise httpx2.ReadTimeout(str(exc), request=request) from exc
        except httpx.TransportError as exc:
            raise httpx2.ConnectError(str(exc), request=request) from exc
        content = resp.read()
        return httpx2.Response(resp.status_code, headers=list(resp.headers.raw), content=content, request=request)


def async_http_client(timeout_s: float, transport: httpx.BaseTransport | None = None) -> httpx2.AsyncClient:
    """Build the HTTP client an SDK client sends through; a synchronous ``transport`` (tests) is bridged."""
    if transport is not None:
        return httpx2.AsyncClient(timeout=timeout_s, transport=SyncTransportBridge(transport))
    return httpx2.AsyncClient(timeout=timeout_s)


def anthropic_model(
    model_name: str, *, api_key: str, base_url: str | None, http_client: httpx2.AsyncClient
) -> AnthropicModel:
    """Build an Anthropic Messages model; ``base_url`` None means Anthropic's API."""
    from anthropic import AsyncAnthropic
    from pydantic_ai.models.anthropic import AnthropicModel
    from pydantic_ai.providers.anthropic import AnthropicProvider

    client = AsyncAnthropic(api_key=api_key, base_url=base_url, http_client=http_client, max_retries=0)
    return AnthropicModel(model_name, provider=AnthropicProvider(anthropic_client=client))


def openai_chat_model(
    model_name: str,
    *,
    api_key: str | None,
    base_url: str | None,
    http_client: httpx2.AsyncClient,
    compatible: bool = False,
) -> OpenAIChatModel:
    """Build an OpenAI Chat Completions model; ``base_url`` None means OpenAI's API.

    ``compatible`` marks a third-party OpenAI-compatible endpoint: its client sends no OpenAI organization or project
    headers, sends no Authorization header when no ``api_key`` is configured, and an endpoint on DeepSeek's API host
    gets DeepSeek's provider and profile (``deepseek_chat_model``).
    """
    from openai import AsyncOpenAI
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.providers.openai import OpenAIProvider

    if compatible and not api_key:

        class _KeylessAsyncOpenAI(AsyncOpenAI):
            @override
            def _validate_headers(self, headers: Any, custom_headers: Any) -> None:
                return

        client: AsyncOpenAI = _KeylessAsyncOpenAI(
            api_key="",
            base_url=base_url,
            http_client=http_client,
            max_retries=0,
            _enforce_credentials=False,
        )
    else:
        client = AsyncOpenAI(api_key=api_key, base_url=base_url, http_client=http_client, max_retries=0)
    if compatible:
        # Keep OpenAI organization and project headers off third-party compatible hosts.
        client.organization = None
        client.project = None
        if base_url is not None and is_deepseek_url(base_url):
            return deepseek_chat_model(model_name, client, base_url=base_url)
    return OpenAIChatModel(model_name, provider=OpenAIProvider(openai_client=client))


__all__ = [
    "TRANSIENT_OUTPUT_MARKERS",
    "SyncTransportBridge",
    "anthropic_model",
    "async_http_client",
    "classify",
    "openai_chat_model",
    "output_failure",
]
