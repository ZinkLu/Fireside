"""Provider SDK clients behind pydantic-ai models, and the provider failures their calls raise.

The SDK clients built here never retry on their own (``max_retries=0``): ``classify`` turns what a model request raised
into a provider failure, and the caller decides whether to retry with ``fireside_llmkit.retry``.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, overload, override

import httpx
import httpx2
from pydantic_ai.exceptions import (
    ContentFilterError,
    ModelAPIError,
    ModelHTTPError,
    ModelQuotaExceededError,
    ModelRequestRejectedError,
    ModelTimeoutError,
    UnexpectedModelBehavior,
    UserError,
)

from fireside_llmkit.deepseek import deepseek_chat_model, is_deepseek_url
from fireside_llmkit.errors import ProviderFailure, ProviderRejected, ProviderTransient
from fireside_llmkit.http import TRANSIENT_STATUS

if TYPE_CHECKING:
    from pydantic_ai.models.anthropic import AnthropicModel
    from pydantic_ai.models.openai import OpenAIChatModel, OpenAIResponsesModel
    from pydantic_ai.providers.openai import OpenAIProvider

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

# A Responses failure in a 200 body or an open stream can carry just the provider's error code or type.
_REQUEST_ERRORS = frozenset(
    {
        "invalid_request_error",
        "invalid_prompt",
        "invalid_json_schema",
        "unsupported_parameter",
        "unsupported_value",
        "data_residency_mismatch",
    }
)


def output_failure(text: str, provider: str) -> ProviderFailure | None:
    """Classify a malformed response that actually contains a provider failure."""
    lowered = text.lower()
    if any(marker in lowered for marker in TRANSIENT_OUTPUT_MARKERS):
        return ProviderTransient(provider, text[:300], kind="overload")
    return None


def _api_failure(exc: ModelAPIError, provider: str) -> ProviderFailure:
    rejected = isinstance(exc, ModelRequestRejectedError | ModelQuotaExceededError)
    if isinstance(exc, ModelHTTPError):
        status = exc.status_code
        body = exc.body
        message = json.dumps(body, ensure_ascii=False, default=str) if body is not None else str(exc)
        if not rejected and (status in TRANSIENT_STATUS or status >= 500):
            return ProviderTransient(provider, message, status=status, retry_after_s=exc.retry_after)
        reason = "content_policy" if "content_policy" in message or "safety" in message else "request"
        return ProviderRejected(provider, message, status=status, reason=reason)
    text = str(exc)
    if rejected or exc.provider_error_code in _REQUEST_ERRORS or exc.provider_error_type in _REQUEST_ERRORS:
        return ProviderRejected(provider, text)
    kind = (
        "timeout"
        if isinstance(exc, ModelTimeoutError) or "timeout" in text.lower() or "timed out" in text.lower()
        else "unreachable"
    )
    return ProviderTransient(provider, text, kind=kind)


@overload
def classify(exc: ProviderFailure | ModelAPIError | UserError, provider: str) -> ProviderFailure: ...
@overload
def classify(exc: BaseException, provider: str) -> ProviderFailure | None: ...
def classify(exc: BaseException, provider: str) -> ProviderFailure | None:
    """Classify a provider exception for retry and reporting."""
    if isinstance(exc, ProviderFailure):
        return exc
    if isinstance(exc, ContentFilterError):
        return ProviderRejected(provider, str(exc), reason="content_policy")
    if isinstance(exc, UnexpectedModelBehavior):
        return output_failure(str(exc), provider)  # Retry transient provider errors that surfaced as schema errors.
    if isinstance(exc, UserError):
        return ProviderRejected(provider, str(exc))
    if isinstance(exc, ModelAPIError):
        return _api_failure(exc, provider)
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


def _openai_provider(
    *,
    api_key: str | None,
    base_url: str | None,
    http_client: httpx2.AsyncClient,
    compatible: bool,
) -> OpenAIProvider:
    from openai import AsyncOpenAI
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
    return OpenAIProvider(openai_client=client)


def openai_chat_model(
    model_name: str,
    *,
    api_key: str | None,
    base_url: str | None,
    http_client: httpx2.AsyncClient,
    compatible: bool = False,
) -> OpenAIChatModel:
    """Build a Chat Completions model, including compatible endpoints that serve OpenAI model names."""
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.profiles.openai import OpenAIModelProfile

    provider = _openai_provider(api_key=api_key, base_url=base_url, http_client=http_client, compatible=compatible)
    if compatible and base_url is not None and is_deepseek_url(base_url):
        return deepseek_chat_model(model_name, provider.client, base_url=base_url)
    # The reasoning/tools restriction is specific to OpenAI's endpoint.
    profile = OpenAIModelProfile(openai_chat_function_tools_require_reasoning_off=False) if compatible else None
    return OpenAIChatModel(model_name, provider=provider, profile=profile)


def openai_model(
    model_name: str,
    *,
    api_key: str,
    base_url: str | None,
    http_client: httpx2.AsyncClient,
    thinking: bool | None = None,
) -> OpenAIChatModel | OpenAIResponsesModel:
    """Choose an official OpenAI model's transport once, for every request in its tool loop."""
    from pydantic_ai.models.openai import OpenAIChatModel, OpenAIResponsesModel, OpenAIResponsesModelSettings

    provider = _openai_provider(api_key=api_key, base_url=base_url, http_client=http_client, compatible=False)
    settings = OpenAIResponsesModelSettings()
    if thinking is not None:
        settings["thinking"] = thinking
    profile = provider.model_profile(model_name) or {}
    if profile.get("openai_chat_function_tools_require_reasoning_off") and (
        thinking is not False or profile.get("thinking_always_enabled")
    ):
        # Replay the caller's local history, including edits between turns, without storing a server-side copy.
        settings["openai_store"] = False
        return OpenAIResponsesModel(model_name, provider=provider, settings=settings)
    return OpenAIChatModel(model_name, provider=provider, settings=settings)


__all__ = [
    "TRANSIENT_OUTPUT_MARKERS",
    "SyncTransportBridge",
    "anthropic_model",
    "async_http_client",
    "classify",
    "openai_chat_model",
    "openai_model",
    "output_failure",
]
