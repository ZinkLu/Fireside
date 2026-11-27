"""Construct provider models and meter all requests in a logical call."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncGenerator, Callable, Coroutine, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, TypeVar, cast, overload, override
from urllib.parse import urlparse

import httpx
import httpx2
import pydantic_ai
from fireside_kernel.context import write_transaction
from fireside_kernel.errors import DomainError, ErrorCode, ProviderError, ValidationError
from pydantic import BaseModel
from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.exceptions import (
    ContentFilterError,
    ModelAPIError,
    ModelHTTPError,
    ModelTimeoutError,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
    UserError,
)
from pydantic_ai.messages import (
    CapabilityPart,
    CompactionPart,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    RetryFeedbackPart,
    SystemPromptPart,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
    is_retry,
)
from pydantic_ai.models import Model, ModelRequestContext, ModelRequestParameters, StreamedResponse
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.output import NativeOutput, OutputSpec, PromptedOutput, ToolOutput
from pydantic_ai.profiles.openai import OpenAIJsonSchemaTransformer
from pydantic_ai.settings import ModelSettings
from pydantic_ai.usage import RequestUsage

from fireside.llm import counters
from fireside.llm._providers.base import CompletionRequest
from fireside.llm._providers.test import TestAdapter
from fireside.llm.errors import (
    ProviderFailure,
    ProviderRejected,
    ProviderTransient,
    ProviderUnavailable,
    to_domain_error,
)
from fireside.llm.models.tokens import estimate_messages_tokens, estimate_tokens
from fireside.llm.retry import delay_for, pause, retry_schedule
from fireside.llm.testing import TestProviderControl
from fireside_models.ids import new_usage_id
from fireside_models.llm import CallContext, Message, ModelSpec, Outcome, Purpose, Usage, UsageRecord

if TYPE_CHECKING:
    from fireside.llm.gateway import Gateway

logger = logging.getLogger(__name__)

# The application manages stderr, including on first launch.
pydantic_ai.BANNER_ENABLED = False  # pyrefly: ignore[bad-assignment]  # Upstream infers Literal[True].

T = TypeVar("T")

_TRANSIENT_STATUS = frozenset({408, 409, 425, 429})
# Classify rate limits, overloaded services and HTML error pages wrapped as model output errors.
_TRANSIENT_OUTPUT_MARKERS = (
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


def _output_failure(text: str, provider: str) -> ProviderFailure | None:
    """Classify a malformed response that actually contains a provider failure."""
    lowered = text.lower()
    if any(marker in lowered for marker in _TRANSIENT_OUTPUT_MARKERS):
        return ProviderTransient(provider, text[:300], kind="overload")
    return None


def flatten(messages: Sequence[ModelMessage], instructions: str | None = None) -> list[Message]:
    """Flatten model traffic for accounting and diagnostics."""
    out: list[Message] = []
    if instructions:
        out.append(Message(role="system", content=instructions))
    for msg in messages:
        if isinstance(msg, ModelRequest):
            if msg.instructions and not instructions:
                out.append(Message(role="system", content=msg.instructions))
            out.extend(m for part in msg.parts if (m := _flatten_request_part(part)) is not None)
        else:
            out.extend(m for part in msg.parts if (m := _flatten_response_part(part)) is not None)
    return out


def _current_instructions(messages: Sequence[ModelMessage]) -> str | None:
    """Return the instructions used on the current request."""
    for msg in reversed(messages):
        if isinstance(msg, ModelRequest) and msg.instructions:
            return msg.instructions
    return None


def _retry_text(part: ToolReturnPart | RetryFeedbackPart) -> str:
    return part.model_response() if isinstance(part, RetryFeedbackPart) else part.model_response_str()


def _flatten_request_part(part: object) -> Message | None:
    if isinstance(part, SystemPromptPart):
        return Message(role="system", content=part.content)
    if isinstance(part, UserPromptPart):
        content = part.content if isinstance(part.content, str) else str(part.content)
        return Message(role="user", content=content)
    if isinstance(part, ToolReturnPart):
        prefix = f"retry:{part.tool_name}" if part.outcome == "retried" else part.tool_name
        return Message(role="user", content=f"[{prefix}] {part.model_response_str()}")
    if isinstance(part, RetryFeedbackPart):
        return Message(role="user", content=f"[retry] {part.model_response()}")
    if isinstance(part, CompactionPart):
        return Message(role="user", content=f"[summary] {part.content}") if part.content else None
    if isinstance(part, CapabilityPart):
        content = part.model_content()
        text = content if isinstance(content, str) else str(content)
        return Message(role="user", content=f"[{part.kind or 'capability'}] {text}") if text else None
    return None


def _flatten_response_part(part: object) -> Message | None:
    if isinstance(part, TextPart):
        return Message(role="assistant", content=part.content)
    if isinstance(part, ToolCallPart):
        return Message(role="assistant", content=f"[call {part.tool_name}] {part.args_as_json_str()}")
    return None


def split_messages(messages: Sequence[Message]) -> tuple[str | None, str | None, list[ModelMessage]]:
    """Separate system instructions, the latest prompt and prior history."""
    system = [m.content for m in messages if m.role == "system"]
    rest = [m for m in messages if m.role != "system"]
    prompt: str | None = None
    if rest and rest[-1].role == "user":
        prompt = rest[-1].content
        rest = rest[:-1]
    return ("\n\n".join(system) or None), prompt, native_history(rest)


def native_history(messages: Sequence[Message]) -> list[ModelMessage]:
    """Project prior conversation turns into their native model roles."""
    history: list[ModelMessage] = []
    for m in messages:
        if m.role == "assistant":
            history.append(ModelResponse(parts=[TextPart(content=m.content)]))
        else:
            history.append(ModelRequest(parts=[UserPromptPart(content=m.content)]))
    return history


def response_text(resp: ModelResponse) -> str:
    """Extract plain response text."""
    parts: list[str] = []
    for p in resp.parts:
        if isinstance(p, TextPart):
            parts.append(p.content)
        elif isinstance(p, ToolCallPart):
            parts.append(f"[call {p.tool_name}] {p.args_as_json_str()}")
    return "\n".join(parts)


@overload
def output_spec[T: BaseModel](schema: type[T], spec: ModelSpec) -> OutputSpec[T]: ...
@overload
def output_spec(schema: None, spec: ModelSpec) -> OutputSpec[str]: ...
@overload
def output_spec[T: BaseModel](schema: type[T] | None, spec: ModelSpec) -> OutputSpec[T] | OutputSpec[str]: ...
def output_spec[T: BaseModel](schema: type[T] | None, spec: ModelSpec) -> OutputSpec[T] | OutputSpec[str]:
    """Select the structured output mechanism supported by the model."""
    if schema is None:
        return str
    caps = spec.capabilities
    if spec.provider in ("openai",) and "json_schema" in caps:
        return NativeOutput(schema)
    if spec.provider.startswith("openai_compatible") and "json_schema" in caps:
        return NativeOutput(schema)
    if "tools" in caps:
        return ToolOutput(schema)
    return PromptedOutput(schema)


def classify(exc: BaseException, provider: str) -> ProviderFailure | None:
    """Classify a provider exception for retry and reporting."""
    if isinstance(exc, ProviderFailure):
        return exc
    if isinstance(exc, ContentFilterError):
        return ProviderRejected(provider, str(exc), reason="content_policy")
    if isinstance(exc, UnexpectedModelBehavior):
        return _output_failure(str(exc), provider)  # Retry transient provider errors that surfaced as schema errors.
    if isinstance(exc, ModelHTTPError):
        status = exc.status_code
        body = exc.body
        message = json.dumps(body, ensure_ascii=False, default=str) if body is not None else str(exc)
        if status in _TRANSIENT_STATUS or status >= 500:
            return ProviderTransient(provider, message, status=status, retry_after_s=_retry_after(exc))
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


def _retry_after(exc: ModelHTTPError) -> float | None:
    return exc.retry_after


@dataclass
class Metering:
    """Accumulate usage across every request in a logical call."""

    gateway: Gateway
    purpose: Purpose
    ctx: CallContext
    spec: ModelSpec
    output_model: type[BaseModel] | None
    max_tokens: int
    temperature: float | None
    timeout_s: float
    n: int
    model: Model = field(init=False)
    tokens_in: int = 0
    tokens_out: int = 0
    tokens_cache_read: int = 0
    requests: int = 0
    repaired: bool = False
    in_repair: bool = False
    last_messages: list[Message] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)
    retry_notes: list[str] = field(default_factory=list)
    started: float = field(default_factory=time.monotonic)
    usage: Usage | None = None
    _observed_request: bool = False
    _closers: list[Callable[[], Coroutine[Any, Any, None]]] = field(default_factory=list)

    @property
    def capability(self) -> AbstractCapability[Any]:
        """Observe validation retries before the next provider request."""
        return _MeteringObserver(self)

    def observe_request(self, messages: Sequence[ModelMessage]) -> None:
        self._observed_request = True
        self._record_retries(messages)

    def _record_retries(self, messages: Sequence[ModelMessage]) -> None:
        last = messages[-1] if messages else None
        retries: list[ToolReturnPart | RetryFeedbackPart] = (
            [p for p in last.parts if is_retry(p)] if isinstance(last, ModelRequest) else []
        )
        self.in_repair = bool(retries)
        if retries:
            self.repaired = True
            self.retry_notes.extend(_retry_text(p) for p in retries)

    @property
    def settings(self) -> ModelSettings:
        s: ModelSettings = {"max_tokens": self.max_tokens, "timeout": self.timeout_s, "thinking": False}
        if self.temperature is not None:
            s["temperature"] = self.temperature
        return s

    @overload
    def output_spec[T: BaseModel](self, schema: type[T]) -> OutputSpec[T]: ...
    @overload
    def output_spec(self, schema: None) -> OutputSpec[str]: ...
    @overload
    def output_spec[T: BaseModel](self, schema: type[T] | None) -> OutputSpec[T] | OutputSpec[str]: ...
    def output_spec[T: BaseModel](self, schema: type[T] | None) -> OutputSpec[T] | OutputSpec[str]:
        # DeepSeek Chat emits structured output through tools even when the endpoint advertises JSON Schema.
        if schema is not None and self.model.system == "deepseek":
            return ToolOutput(schema)
        return output_spec(schema, self.spec)

    @property
    def supports_tools(self) -> bool:
        return self.gateway.supports_tools(self.spec)

    def before_request(self, messages: list[ModelMessage], params: ModelRequestParameters) -> None:
        cancel = self.ctx.cancel_check
        if cancel is not None:
            cancel()
        # Only the latest instructions are sent, though every historical request stores a copy.
        # Count those instructions once to avoid premature overflow on tool or repair rounds.
        flat = flatten(messages, _current_instructions(messages))
        self.last_messages = flat
        if not self._observed_request:
            self._record_retries(messages)
        tool_tokens = sum(
            estimate_tokens(json.dumps(t.parameters_json_schema, ensure_ascii=False))
            for t in (*params.function_tools, *params.output_tools)
        )
        est_in = estimate_messages_tokens(flat, self.spec.id) + tool_tokens
        if est_in + self.max_tokens > self.spec.context_window:
            logger.warning(
                "context overflow purpose=%s model=%s est_in=%d out=%d window=%d",
                self.purpose,
                self.spec.id,
                est_in,
                self.max_tokens,
                self.spec.context_window,
            )
            raise ValidationError(
                "The request exceeds the model context window",
                {
                    "reason": "context_overflow",
                    "est_in": est_in,
                    "window": self.spec.context_window,
                    "model": self.spec.id,
                },
            )

    def after_response(self, resp: ModelResponse) -> None:
        self._observed_request = False
        self.in_repair = False
        self.requests += 1
        self.tokens_in += resp.usage.input_tokens or 0
        self.tokens_out += resp.usage.output_tokens or 0
        # Some compatible endpoints only include DeepSeek's prompt_cache_hit_tokens field.
        # Read it from the provider details to bill cached input at the correct rate.
        usage = resp.usage
        self.tokens_cache_read += usage.cache_read_tokens or usage.details.get("prompt_cache_hit_tokens", 0)
        if any(isinstance(p, ThinkingPart) for p in resp.parts):
            logger.info("model returned thinking parts for %s; they are dropped (thinking is disabled)", self.purpose)
        self.outputs.append(response_text(resp))

    async def with_retry(self, fn: Callable[[], Coroutine[Any, Any, T]]) -> T:
        gw = self.gateway
        schedule = retry_schedule(gw.retry_policy, gw.rng)
        attempt = 0
        while True:
            try:
                # Release the concurrency slot during backoff so other requests can proceed.
                async with gw.limiter.slot(self.spec.provider):
                    return await fn()
            except DomainError:
                raise
            except Exception as exc:  # noqa: BLE001 - Classify provider exceptions before retry or translation.
                failure = classify(exc, self.spec.provider)
                if failure is None:
                    raise
                if isinstance(failure, ProviderTransient):
                    scheduled = next(schedule, None)
                    if scheduled is not None:
                        delay = delay_for(gw.retry_policy, scheduled, failure.retry_after_s)
                        attempt += 1
                        logger.warning(
                            "transient provider error (%s, status=%s); retry %d/%d in %.2fs",
                            failure.provider,
                            failure.status,
                            attempt,
                            gw.retry_policy.max_retries,
                            delay,
                        )
                        await pause(gw.sleep, delay)
                        continue
                    logger.warning("giving up after %d retries: %s", attempt, failure)
                logger.warning("llm call #%d failed: %s", self.n, failure)
                raise to_domain_error(failure, model=self.spec.id, purpose=self.purpose.value) from exc

    async def finish(self, outcome: Outcome) -> Usage:
        latency_ms = int((time.monotonic() - self.started) * 1000)
        spec = self.spec
        cost = spec.call_cost(self.tokens_in, self.tokens_out, self.tokens_cache_read)
        usage = Usage(
            tokens_in=self.tokens_in,
            tokens_out=self.tokens_out,
            tokens_cache_read=self.tokens_cache_read,
            cost_usd_micros=cost,
            model=spec.id,
            latency_ms=latency_ms,
            cost_unknown=not spec.price_known,
        )
        ctx = self.ctx
        from fireside_kernel.context import trace_id as trace_id_var

        rec = UsageRecord(
            id=new_usage_id(),
            ts=self.gateway.clock.now(),
            purpose=self.purpose,
            provider=spec.provider,
            model=spec.id,
            outcome=outcome,
            tokens_in=self.tokens_in,
            tokens_out=self.tokens_out,
            tokens_cache_read=self.tokens_cache_read,
            cost_usd_micros=cost,
            cost_unknown=usage.cost_unknown,
            latency_ms=latency_ms,
            world_id=ctx.world_id,
            game_id=ctx.game_id,
            seat_id=ctx.seat_id,
            job_id=ctx.job_id,
            trace_id=ctx.trace_id or trace_id_var.get(),
        )
        await self.gateway.ledger.safe_record(rec)
        if self.gateway.config.keep_prompts:
            await asyncio.to_thread(self.gateway._keep_prompt, rec, self.last_messages, self.outputs)
        self.usage = usage
        logger.info(
            "llm call #%d done purpose=%s model=%s outcome=%s requests=%d tokens=%d/%d cache_read=%d",
            self.n,
            self.purpose,
            spec.id,
            outcome,
            self.requests,
            self.tokens_in,
            self.tokens_out,
            self.tokens_cache_read,
        )
        return usage

    async def aclose(self) -> None:
        for close in self._closers:
            try:
                await close()
            except Exception:  # noqa: BLE001
                logger.debug("closing http client failed", exc_info=True)


class _MeteringObserver(AbstractCapability[Any]):
    """Capture retries before pydantic-ai transforms the repair message."""

    def __init__(self, metering: Metering) -> None:
        self._metering = metering

    @override
    async def before_model_request(
        self, ctx: RunContext[Any], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        self._metering.observe_request(request_context.messages)
        return request_context


@dataclass(init=False)
class MeteredModel(WrapperModel):
    """Apply cancellation, context limits, provider settings, retries and usage accounting."""

    metering: Metering

    def __init__(self, wrapped: Model, metering: Metering) -> None:
        super().__init__(wrapped)
        self.metering = metering

    def _request_settings(self, supplied: ModelSettings | None) -> ModelSettings:
        from pydantic_ai.models.anthropic import AnthropicModelSettings
        from pydantic_ai.models.openai import OpenAIChatModelSettings

        settings: ModelSettings = {**(supplied or {}), "thinking": False}
        ctx = self.metering.ctx
        if ctx.game_id and ctx.seat_id:
            if self.metering.spec.provider == "anthropic":
                anthropic = cast(AnthropicModelSettings, settings)
                anthropic["anthropic_cache_instructions"] = True
                anthropic["anthropic_cache_tool_definitions"] = True
                anthropic["anthropic_cache_messages"] = True
            elif self.metering.spec.provider == "openai" or self.metering.spec.provider.startswith(
                "openai_compatible:"
            ):
                openai = cast(OpenAIChatModelSettings, settings)
                openai["openai_prompt_cache_key"] = f"{ctx.game_id}:{ctx.seat_id}"
        if self.wrapped.system == "deepseek":
            extra = settings.get("extra_body")
            settings["extra_body"] = {**(extra if isinstance(extra, dict) else {}), "thinking": {"type": "disabled"}}
        return settings

    @override
    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        m = self.metering
        if isinstance(self.wrapped, _DeepSeekBetaChatModel):
            # Inlining repeats referenced definitions; account for the exact outgoing tool schemas.
            model_request_parameters = self.wrapped.customize_request_parameters(model_request_parameters)
        m.before_request(messages, model_request_parameters)
        settings = self._request_settings(model_settings)
        resp = await m.with_retry(lambda: self.wrapped.request(messages, settings, model_request_parameters))
        m.after_response(resp)
        return resp

    @override
    @asynccontextmanager
    async def request_stream(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
        run_context: RunContext[Any] | None = None,
    ) -> AsyncGenerator[StreamedResponse]:
        m = self.metering
        if isinstance(self.wrapped, _DeepSeekBetaChatModel):
            model_request_parameters = self.wrapped.customize_request_parameters(model_request_parameters)
        m.before_request(messages, model_request_parameters)
        settings = self._request_settings(model_settings)
        async with AsyncExitStack() as stack:
            # Retry only while opening the stream. Replaying an emitted chunk duplicates output and cost.
            stream = await m.with_retry(
                lambda: stack.enter_async_context(
                    self.wrapped.request_stream(messages, settings, model_request_parameters, run_context)
                )
            )
            try:
                yield stream
            finally:
                m.after_response(stream.get())


def _offline_tool_call(text: str, info: AgentInfo) -> ToolCallPart | None:
    try:
        parsed = json.loads(text)
    except ValueError:
        return None
    if not isinstance(parsed, dict):
        return None
    tool, arguments = parsed.get("tool_name"), parsed.get("arguments")
    if isinstance(tool, str) and isinstance(arguments, dict) and any(t.name == tool for t in info.function_tools):
        return ToolCallPart(tool_name=tool, args=arguments)
    if info.output_tools:
        return ToolCallPart(tool_name=info.output_tools[0].name, args=text)
    return None


class _TestModelFunction:
    """Deterministic function model for the offline provider."""

    def __init__(self, metering: Metering) -> None:
        self.m = metering
        self.adapter = TestAdapter()

    def __call__(self, messages: list[ModelMessage], info: AgentInfo, *, apply_latency: bool = True) -> ModelResponse:
        m = self.m
        flat = flatten(messages, info.instructions)
        structured = bool(info.output_tools) or info.model_request_parameters.output_object is not None
        last = messages[-1] if messages else None
        repair = m.in_repair or (isinstance(last, ModelRequest) and any(is_retry(p) for p in last.parts))
        req = CompletionRequest(
            spec=m.spec,
            messages=tuple(flat),
            purpose=m.purpose,
            ctx=m.ctx,
            max_tokens=m.max_tokens,
            temperature=m.temperature,
            timeout_s=m.timeout_s,
            schema_name=m.output_model.__name__ if structured and m.output_model else None,
            output_model=m.output_model if structured else None,
            native_schema=True,
            repair=repair,
        )
        res = self.adapter.complete(req, apply_latency=apply_latency)
        usage = RequestUsage(input_tokens=res.tokens_in, output_tokens=res.tokens_out)
        part = _offline_tool_call(res.text, info)
        if part is not None:
            return ModelResponse(parts=[part], usage=usage, model_name=m.spec.id)
        return ModelResponse(parts=[TextPart(content=res.text)], usage=usage, model_name=m.spec.id)

    async def stream(
        self, messages: list[ModelMessage], info: AgentInfo
    ) -> AsyncGenerator[str | dict[int, DeltaToolCall]]:
        delay_ms = TestProviderControl.current_latency_ms()
        if delay_ms > 0:
            await asyncio.sleep(delay_ms / 1000)
        response = self(messages, info, apply_latency=False)
        for index, part in enumerate(response.parts):
            if isinstance(part, TextPart):
                for offset in range(0, len(part.content), 12):
                    yield part.content[offset : offset + 12]
            elif isinstance(part, ToolCallPart):
                yield {index: DeltaToolCall(name=part.tool_name, json_args="")}
                args = part.args_as_json_str()
                for offset in range(0, len(args), 12):
                    yield {index: DeltaToolCall(json_args=args[offset : offset + 12])}


class _DeepSeekBetaJsonSchemaTransformer(OpenAIJsonSchemaTransformer):
    """Adapt tool schemas to the constraints of the DeepSeek beta endpoint."""

    def __init__(self, schema: dict[str, Any], *, strict: bool | None = None) -> None:
        super().__init__(schema, strict=strict)
        self.prefer_inlined_defs = True
        # The OpenAI root-ref rewrite would reinsert the untransformed definition after inlining.
        self.root_ref = None

    @override
    def _walk_def(self, key: str, siblings: dict[str, Any]) -> dict[str, Any]:
        definition = self.defs.get(key)
        if not isinstance(definition, dict):
            raise UserError("DeepSeek beta strict cannot resolve this local schema reference")
        conflicts = {name for name in siblings if name in definition and siblings[name] != definition[name]}
        # Titles are annotations discarded by the SDK; a field title cannot conflict with a constraint.
        if conflicts - {"description", "title"}:
            raise UserError("DeepSeek beta strict cannot inline conflicting reference constraints")
        if "description" in conflicts:
            siblings = {**siblings, "description": f"{definition['description']}\n{siblings['description']}"}
        return super()._walk_def(key, siblings)

    @override
    def transform(self, schema: dict[str, Any]) -> dict[str, Any]:
        # Recursive references remain after the SDK's inlining attempt; do not invent an empty object.
        if "$ref" in schema:
            raise UserError("DeepSeek beta strict cannot inline a recursive schema reference")
        if any(not isinstance(case, dict) or not isinstance(case.get("type"), str) for case in schema.get("anyOf", [])):
            raise UserError("DeepSeek beta strict requires a type on every union branch after reference inlining")
        # A closed object cannot faithfully represent dynamic map keys or tuple positions.
        unsupported = {
            "allOf",
            "oneOf",
            "prefixItems",
            "patternProperties",
            "unevaluatedProperties",
            "propertyNames",
            "minProperties",
            "maxProperties",
            "unevaluatedItems",
            "contains",
            "minContains",
            "maxContains",
            "uniqueItems",
        }.intersection(schema)
        if unsupported or schema.get("additionalProperties") not in (None, False):
            raise UserError("DeepSeek beta strict cannot represent this schema without changing its structure")
        # These documented unsupported constraints stay enforced by local output/tool validators.
        bounds = [
            f"{key}={schema.pop(key)}" for key in ("minLength", "maxLength", "minItems", "maxItems") if key in schema
        ]
        if bounds:
            description = schema.get("description", "")
            schema["description"] = f"{description} ({', '.join(bounds)})" if description else ", ".join(bounds)
        if "const" in schema:
            schema["enum"] = [schema.pop("const")]
        return super().transform(schema)


class _DeepSeekBetaChatModel(OpenAIChatModel):
    """Send the exact normalized schemas used for request budgeting."""

    @override
    def customize_request_parameters(self, model_request_parameters: ModelRequestParameters) -> ModelRequestParameters:
        model_request_parameters = replace(
            model_request_parameters,
            function_tools=[replace(tool, strict=True) for tool in model_request_parameters.function_tools],
            output_tools=[replace(tool, strict=True) for tool in model_request_parameters.output_tools],
        )
        return super().customize_request_parameters(model_request_parameters)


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


def _client(timeout_s: float, transport: httpx.BaseTransport | None) -> httpx2.AsyncClient:
    if transport is not None:
        return httpx2.AsyncClient(timeout=timeout_s, transport=SyncTransportBridge(transport))
    return httpx2.AsyncClient(timeout=timeout_s)


def _build_openai_model(gateway: Gateway, m: Metering, provider: str) -> Model:
    """Build the provider's chat model and bind its HTTP client lifetime to the call."""
    from openai import AsyncOpenAI
    from pydantic_ai.providers.openai import OpenAIProvider

    spec = m.spec
    cfg = gateway.config.providers
    transport = gateway.adapters.transport
    if provider == "openai":
        key = gateway.secrets.get("openai")
        if not key:
            raise ProviderUnavailable("openai", "missing api key", reason="missing_key")
        base_url = cfg.openai.base_url or None
        timeout_s = cfg.openai.timeout_s
    else:
        name = provider.partition(":")[2]
        ep = next((c for c in cfg.compatible if c.name == name), None)
        if ep is None:
            raise ProviderUnavailable(provider, "unknown endpoint", reason="unknown_provider")
        key = gateway.secrets.get(name) or "local"
        base_url, timeout_s = ep.base_url, ep.timeout_s
    http = _client(timeout_s, transport)
    m._closers.append(http.aclose)
    oa = AsyncOpenAI(api_key=key, base_url=base_url, http_client=http, max_retries=0)
    if provider.startswith("openai_compatible:"):
        # Keep OpenAI organization and project headers off third-party compatible hosts.
        oa.organization = None
        oa.project = None
    if provider.startswith("openai_compatible:") and urlparse(base_url or "").hostname == "api.deepseek.com":
        from pydantic_ai.profiles.openai import OpenAIModelProfile
        from pydantic_ai.providers.deepseek import DeepSeekProvider

        endpoint = urlparse(base_url or "")
        beta = endpoint.scheme == "https" and endpoint.path.rstrip("/") == "/beta"
        model_class = _DeepSeekBetaChatModel if beta else OpenAIChatModel
        profile = OpenAIModelProfile(
            json_schema_transformer=_DeepSeekBetaJsonSchemaTransformer if beta else OpenAIJsonSchemaTransformer,
            openai_chat_supports_max_completion_tokens=False,
            openai_supports_strict_tool_definition=beta,
            # MeteredModel supplies DeepSeek's explicit thinking switch on every request.
            supports_thinking=False,
            thinking_enabled_by_default=False,
        )
        return model_class(spec.api_model, provider=DeepSeekProvider(openai_client=oa), profile=profile)
    return OpenAIChatModel(spec.api_model, provider=OpenAIProvider(openai_client=oa))


def build_raw_model(gateway: Gateway, m: Metering) -> Model:
    """Construct a provider model for one metering session."""
    spec = m.spec
    provider = spec.provider
    cfg = gateway.config.providers
    transport = gateway.adapters.transport
    if provider == "test":
        test_model = _TestModelFunction(m)
        return FunctionModel(test_model, stream_function=test_model.stream, model_name=spec.id)
    if provider == "anthropic":
        from anthropic import AsyncAnthropic
        from pydantic_ai.models.anthropic import AnthropicModel
        from pydantic_ai.providers.anthropic import AnthropicProvider

        key = gateway.secrets.get("anthropic")
        if not key:
            raise ProviderUnavailable("anthropic", "missing api key", reason="missing_key")
        http = _client(cfg.anthropic.timeout_s, transport)
        m._closers.append(http.aclose)
        client = AsyncAnthropic(api_key=key, base_url=cfg.anthropic.base_url or None, http_client=http, max_retries=0)
        return AnthropicModel(spec.api_model, provider=AnthropicProvider(anthropic_client=client))
    if provider == "openai" or provider.startswith("openai_compatible:"):
        return _build_openai_model(gateway, m, provider)
    plugin = gateway.adapters.plugins.get(provider)
    if plugin is not None:
        return plugin.model_factory(gateway.adapters.plugin_context, spec, m)
    raise ProviderError(
        ErrorCode.E_PROVIDER_UNAVAILABLE,
        f"Provider is not configured: {provider}",
        provider=provider,
        reason="unknown_provider",
    )


def _invalid_output_error(
    exc: UnexpectedModelBehavior, m: Metering, spec: ModelSpec, purpose: Purpose
) -> ProviderError:
    """Report transport failures separately from schema validation failures."""
    failure = _output_failure(" ".join([*m.retry_notes, str(exc)]), spec.provider)
    if failure is not None:
        logger.warning("provider %s output failure reclassified: %s", spec.provider, str(exc)[:200])
        return to_domain_error(failure, model=spec.id, purpose=purpose.value)
    logger.error("model output invalid for %s after repair: %s", purpose, exc)
    return ProviderError(
        ErrorCode.E_MODEL_OUTPUT_INVALID,
        "The response did not match the required structure",
        provider=spec.provider,
        model=spec.id,
        purpose=purpose.value,
        errors=[*m.retry_notes, str(exc)][-10:],
    )


@asynccontextmanager
async def metered(
    gateway: Gateway,
    purpose: Purpose,
    ctx: CallContext,
    *,
    output_model: type[BaseModel] | None = None,
    max_tokens: int | None = None,
    temperature: float | None = None,
    timeout_s: float | None = None,
) -> AsyncGenerator[Metering]:
    """Account for a logical model call, including retries and cancellation."""
    ensure_outside_write_transaction(purpose.value)
    n = counters.bump()  # Count both failed and successful calls.
    spec = gateway.router.resolve(purpose, ctx)
    out_tokens = max_tokens or min(
        spec.max_output_tokens or gateway.config.limits.default_max_output_tokens,
        gateway.config.limits.default_max_output_tokens,
    )
    m = Metering(
        gateway=gateway,
        purpose=purpose,
        ctx=ctx,
        spec=spec,
        output_model=output_model,
        max_tokens=out_tokens,
        temperature=temperature,
        timeout_s=timeout_s or gateway.config.limits.default_timeout_s,
        n=n,
    )
    logger.info(
        "llm call #%d purpose=%s model=%s schema=%s game=%s seat=%s",
        n,
        purpose,
        spec.id,
        output_model.__name__ if output_model else None,
        ctx.game_id,
        ctx.seat_id,
    )
    outcome: Outcome = "failed"
    # The total deadline covers tools, queues, retries and backoff.
    # Keep it at least as long as the individual request timeout.
    round_budget = max(gateway.config.deadline_s, m.timeout_s)
    deadline = asyncio.timeout(round_budget)
    try:
        try:
            m.model = MeteredModel(build_raw_model(gateway, m), m)
        except ProviderFailure as exc:
            raise to_domain_error(exc, model=spec.id, purpose=purpose.value) from exc
        # Streaming heartbeats reset read timeouts, so a separate deadline bounds the full call.
        async with deadline:
            yield m
        outcome = "repaired" if m.repaired else "ok"
    except TimeoutError as exc:
        if not deadline.expired():
            raise
        logger.warning("llm call #%d exceeded %.1fs total deadline", n, round_budget)
        raise to_domain_error(
            ProviderTransient(spec.provider, "model turn deadline exceeded", kind="timeout"),
            model=spec.id,
            purpose=purpose.value,
        ) from exc
    except UnexpectedModelBehavior as exc:
        raise _invalid_output_error(exc, m, spec, purpose) from exc
    except UsageLimitExceeded as exc:
        logger.warning("usage limit exceeded for %s: %s", purpose, exc)
        raise ProviderError(
            ErrorCode.E_MODEL_OUTPUT_INVALID,
            "The model did not finish within the allowed steps",
            provider=spec.provider,
            model=spec.id,
            purpose=purpose.value,
            errors=[str(exc)],
        ) from exc
    except DomainError as exc:
        if exc.code in (ErrorCode.E_CANCELLED, ErrorCode.E_INTERRUPTED):
            outcome = "cancelled"
            logger.info("llm call #%d cancelled", n)
        raise
    except BaseException as exc:
        if not isinstance(exc, Exception) or type(exc).__name__ in ("RunCancelledError", "CancelledError"):
            outcome = "cancelled"
            logger.info("llm call #%d cancelled (%s)", n, type(exc).__name__)
        raise
    finally:
        await m.finish(outcome)
        await m.aclose()


def ensure_outside_write_transaction(what: str) -> None:
    """Prevent inference from holding the SQLite write lock."""
    if write_transaction.get():
        raise RuntimeError(f"model call ({what}) inside a write transaction; precompute it before @transaction")


__all__ = [
    "MeteredModel",
    "Metering",
    "flatten",
    "metered",
    "output_spec",
    "split_messages",
]
