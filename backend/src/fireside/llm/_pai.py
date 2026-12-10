"""Construct provider models and meter all requests in a logical call."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from collections.abc import AsyncGenerator, Callable, Coroutine, Mapping, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Final, TypeVar, cast, overload, override

import pydantic_ai
from fireside_kernel.context import write_transaction
from fireside_kernel.errors import DomainError, ErrorCode, ProviderError, ValidationError
from fireside_llmkit.deepseek import DeepSeekBetaChatModel
from fireside_llmkit.errors import ProviderFailure, ProviderTransient, ProviderUnavailable
from fireside_llmkit.retry import delay_for, pause, retry_schedule
from fireside_llmkit.sdk import (
    anthropic_model,
    async_http_client,
    classify,
    openai_compatible_model,
    openai_model,
    output_failure,
)
from pydantic import BaseModel
from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.exceptions import ModelAPIError, UnexpectedModelBehavior, UsageLimitExceeded, UserError
from pydantic_ai.messages import (
    CachePoint,
    CapabilityPart,
    CompactionPart,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    RetryFeedbackPart,
    SystemPromptPart,
    TextContent,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
    UserContent,
    UserPromptPart,
    is_retry,
)
from pydantic_ai.models import Model, ModelRequestContext, ModelRequestParameters, StreamedResponse
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.output import NativeOutput, OutputSpec, PromptedOutput, ToolOutput
from pydantic_ai.settings import ModelSettings
from pydantic_ai.usage import RequestUsage

from fireside.llm import counters
from fireside.llm._providers.base import CompletionRequest
from fireside.llm._providers.test import TestAdapter
from fireside.llm.errors import to_domain_error
from fireside.llm.models.tokens import estimate_messages_tokens, estimate_tokens
from fireside.llm.testing import TestProviderControl
from fireside.models.ids import new_usage_id
from fireside.models.llm import CallContext, Message, ModelSpec, Outcome, Purpose, Usage, UsageRecord

if TYPE_CHECKING:
    from fireside.llm.gateway import Gateway

logger = logging.getLogger(__name__)

# The application manages stderr, including on first launch.
pydantic_ai.BANNER_ENABLED = False  # pyrefly: ignore[bad-assignment]  # Upstream infers Literal[True].

T = TypeVar("T")

#: OpenAI rejects a prompt_cache_key longer than 64 characters, and a game ID and a seat ID together already take 62,
#: so the key is a fixed-length digest of its namespace.
PROMPT_CACHE_KEY_CHARS = 32


#: Purposes whose requests extend another purpose's prompt prefix byte for byte, and so share its cache namespace:
#: a voice fork resends the front-stage GM's instructions, tools and history before its own short tail.
SHARED_CACHE_NAMESPACES: Final[Mapping[Purpose, Purpose]] = {Purpose.gm_voice: Purpose.gm_turn}


def prompt_cache_key(ctx: CallContext, purpose: Purpose) -> str:
    """The OpenAI prompt-cache key of one seat's calls for one purpose.

    The front-stage GM, the backstage Director, the channel judge and compaction all call for the GM seat, each with
    its own instructions and tools, so each purpose keeps a cache namespace of its own. A voice fork shares the
    front-stage GM's, whose prefix it repeats.
    """
    namespace = SHARED_CACHE_NAMESPACES.get(purpose, purpose)
    scope = f"{ctx.game_id}:{ctx.seat_id}:{namespace.value}"
    return hashlib.sha256(scope.encode()).hexdigest()[:PROMPT_CACHE_KEY_CHARS]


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


def _prompt_text(content: str | Sequence[UserContent]) -> str:
    """A user prompt as the model reads it: its parts in order, a blank line apart; a cache point adds no text."""
    if isinstance(content, str):
        return content
    return "\n\n".join(
        item if isinstance(item, str) else item.content if isinstance(item, TextContent) else str(item)
        for item in content
        if not isinstance(item, CachePoint)
    )


def _has_cache_point(part: UserPromptPart) -> bool:
    return not isinstance(part.content, str) and any(isinstance(item, CachePoint) for item in part.content)


def _marks_cache_point(messages: Sequence[ModelMessage]) -> bool:
    """Whether the request's newest user prompt, the one its run started with, marks its own cache point.

    That run places its message breakpoint itself: what follows the point goes with the run's own requests only, so
    no later conversation could read a cache entry that includes it.
    """
    for message in reversed(messages):
        if isinstance(message, ModelRequest) and (
            prompts := [part for part in message.parts if isinstance(part, UserPromptPart)]
        ):
            return any(_has_cache_point(part) for part in prompts)
    return False


def _without_cache_points(messages: list[ModelMessage]) -> list[ModelMessage]:
    """The messages with the cache points of their user prompts left out; the text around them stays in order."""
    kept: list[ModelMessage] = []
    for message in messages:
        if isinstance(message, ModelRequest) and any(
            isinstance(part, UserPromptPart) and _has_cache_point(part) for part in message.parts
        ):
            parts = [
                replace(part, content=[item for item in part.content if not isinstance(item, CachePoint)])
                if isinstance(part, UserPromptPart) and not isinstance(part.content, str)
                else part
                for part in message.parts
            ]
            message = replace(message, parts=parts)
        kept.append(message)
    return kept


def _flatten_request_part(part: object) -> Message | None:
    if isinstance(part, SystemPromptPart):
        return Message(role="system", content=part.content)
    if isinstance(part, UserPromptPart):
        return Message(role="user", content=_prompt_text(part.content))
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


@dataclass
class Metering:
    """Accumulate usage across every request in a logical call."""

    gateway: Gateway
    purpose: Purpose
    ctx: CallContext
    spec: ModelSpec
    output_model: type[BaseModel] | None
    max_tokens: int | None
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
        s: ModelSettings = {"timeout": self.timeout_s}
        if self.max_tokens is not None:
            s["max_tokens"] = self.max_tokens
        if self.temperature is not None:
            s["temperature"] = self.temperature
        thinking = self.spec.thinking if self.spec.thinking is not None else self.gateway.config.thinking
        if thinking is not None:
            s["thinking"] = thinking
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
        reserve = self.max_tokens or 0
        if est_in + reserve > self.spec.context_window:
            logger.warning(
                "context overflow purpose=%s model=%s est_in=%d out=%d window=%d",
                self.purpose,
                self.spec.id,
                est_in,
                reserve,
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
        thinking = self.spec.thinking if self.spec.thinking is not None else self.gateway.config.thinking
        if thinking is False and any(isinstance(p, ThinkingPart) for p in resp.parts):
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

    def _request_settings(self, supplied: ModelSettings | None, messages: Sequence[ModelMessage] = ()) -> ModelSettings:
        from pydantic_ai.models.anthropic import AnthropicModelSettings
        from pydantic_ai.models.openai import OpenAIChatModelSettings

        settings: ModelSettings = {**(supplied or {})}
        cfg = self.metering.gateway.config
        thinking = self.metering.spec.thinking if self.metering.spec.thinking is not None else cfg.thinking
        if thinking is not None and "thinking" not in settings:
            settings["thinking"] = thinking
        ctx = self.metering.ctx
        if self._caches_prompts():
            if self.metering.spec.provider == "anthropic":
                anthropic = cast(AnthropicModelSettings, settings)
                anthropic["anthropic_cache_instructions"] = True
                anthropic["anthropic_cache_tool_definitions"] = True
                # A prompt's own cache point ends the cached prefix. The automatic breakpoint on the last block
                # would also cache the text after it, which no later conversation sends again.
                if not _marks_cache_point(messages):
                    anthropic["anthropic_cache_messages"] = True
            elif self.metering.spec.provider == "openai" or self.metering.spec.provider.startswith(
                "openai_compatible:"
            ):
                openai = cast(OpenAIChatModelSettings, settings)
                openai["openai_prompt_cache_key"] = prompt_cache_key(ctx, self.metering.purpose)
        if self.wrapped.system == "deepseek" and settings.get("thinking") is not None:
            extra = settings.get("extra_body")
            extra_dict = dict(extra) if isinstance(extra, dict) else {}
            if "thinking" not in extra_dict:
                extra_dict["thinking"] = {"type": "enabled" if settings["thinking"] else "disabled"}
                settings["extra_body"] = extra_dict
        return settings

    def _caches_prompts(self) -> bool:
        """Whether this request asks its provider to cache the prompt: configured, and for one seat of a game."""
        ctx = self.metering.ctx
        configured = self.metering.spec.prompt_cache
        enabled = self.metering.gateway.config.prompt_cache if configured is None else configured
        return bool(enabled and ctx.game_id and ctx.seat_id)

    def _outgoing(self, messages: list[ModelMessage]) -> list[ModelMessage]:
        """The messages as the provider receives them.

        Anthropic caches nothing a request does not mark, so without prompt caching configured a prompt's own cache
        points are left out as well and the request carries no cache marker. Other providers keep them: OpenAI caches
        implicitly either way, and a cache point keeps the boundary its next request reads from.
        """
        if self.metering.spec.provider == "anthropic" and not self._caches_prompts():
            return _without_cache_points(messages)
        return messages

    @override
    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        m = self.metering
        if isinstance(self.wrapped, DeepSeekBetaChatModel):
            # Inlining repeats referenced definitions; account for the exact outgoing tool schemas.
            model_request_parameters = self.wrapped.customize_request_parameters(model_request_parameters)
        messages = self._outgoing(messages)
        m.before_request(messages, model_request_parameters)
        settings = self._request_settings(model_settings, messages)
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
        if isinstance(self.wrapped, DeepSeekBetaChatModel):
            model_request_parameters = self.wrapped.customize_request_parameters(model_request_parameters)
        messages = self._outgoing(messages)
        m.before_request(messages, model_request_parameters)
        settings = self._request_settings(model_settings, messages)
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


def _offline_tool_parts(text: str, info: AgentInfo) -> list[TextPart | ToolCallPart] | None:
    """The parts of an offline reply that calls a tool: `{"tool_name": ..., "arguments": {...}}`, optionally with the
    `"text"` the model writes before the call, as a model writes a note before it uses a tool."""
    try:
        parsed = json.loads(text)
    except ValueError:
        return None
    if not isinstance(parsed, dict):
        return None
    tool, arguments, note = parsed.get("tool_name"), parsed.get("arguments"), parsed.get("text")
    named = (*info.function_tools, *info.output_tools)
    if isinstance(tool, str) and isinstance(arguments, dict) and any(t.name == tool for t in named):
        call = ToolCallPart(tool_name=tool, args=arguments)
        return [TextPart(content=note), call] if isinstance(note, str) and note else [call]
    if info.output_tools:
        return [ToolCallPart(tool_name=info.output_tools[0].name, args=text)]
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
        parts = _offline_tool_parts(res.text, info)
        if parts is not None:
            return ModelResponse(parts=parts, usage=usage, model_name=m.spec.id)
        return ModelResponse(parts=[TextPart(content=res.text)], usage=usage, model_name=m.spec.id)

    async def respond(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        """Answer one request; the simulated latency is awaited, so cancelling the turn stops the call at once."""
        delay_ms = TestProviderControl.current_latency_ms()
        if delay_ms > 0:
            await asyncio.sleep(delay_ms / 1000)
        return self(messages, info, apply_latency=False)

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


def _resolve_timeout(gateway: Gateway, provider: str, override: float | None) -> float:
    """Resolve the single unified timeout for one logical run (call override > endpoint override > llm.timeout_s)."""
    if override is not None:
        return override
    cfg = gateway.config.providers
    if provider in ("anthropic", "openai") and cfg[provider].timeout_s is not None:
        return cfg[provider].timeout_s  # type: ignore[return-value] - The None case returned above.
    if provider.startswith("openai_compatible:"):
        ep = gateway.adapters.compatible_endpoint(provider)
        if ep is not None and ep.timeout_s is not None:
            return ep.timeout_s
    return gateway.config.timeout_s


def _build_openai_model(gateway: Gateway, m: Metering, provider: str) -> Model:
    """Build OpenAI's own models on the Responses API and compatible endpoints on Chat Completions.

    The provider alone decides: an official model uses Responses for every purpose and reasoning setting, and a
    compatible endpoint uses Chat Completions even when it serves an OpenAI model name. The HTTP client's lifetime is
    bound to the call.
    """
    http = async_http_client(m.timeout_s, gateway.adapters.transport)
    m._closers.append(http.aclose)
    if provider == "openai":
        key = gateway.secrets.get("openai")
        if not key:
            raise ProviderUnavailable("openai", "missing api key", reason="missing_key")
        base_url = gateway.config.providers["openai"].base_url or None
        return openai_model(m.spec.api_model, api_key=key, base_url=base_url, http_client=http)
    ep = gateway.adapters.compatible_endpoint(provider)
    if ep is None or ep.base_url is None:
        raise ProviderUnavailable(provider, "unknown endpoint", reason="unknown_provider")
    return openai_compatible_model(
        m.spec.api_model,
        api_key=gateway.secrets.get(provider.partition(":")[2]),
        base_url=ep.base_url,
        http_client=http,
    )


def build_raw_model(gateway: Gateway, m: Metering) -> Model:
    """Construct a provider model for one metering session."""
    spec = m.spec
    provider = spec.provider
    cfg = gateway.config.providers
    transport = gateway.adapters.transport
    if provider == "test":
        test_model = _TestModelFunction(m)
        return FunctionModel(test_model.respond, stream_function=test_model.stream, model_name=spec.id)
    if provider == "anthropic":
        key = gateway.secrets.get("anthropic")
        if not key:
            raise ProviderUnavailable("anthropic", "missing api key", reason="missing_key")
        http = async_http_client(m.timeout_s, transport)
        m._closers.append(http.aclose)
        return anthropic_model(
            spec.api_model, api_key=key, base_url=cfg["anthropic"].base_url or None, http_client=http
        )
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
    failure = output_failure(" ".join([*m.retry_notes, str(exc)]), spec.provider)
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
    spec: ModelSpec | None = None,
) -> AsyncGenerator[Metering]:
    """Account for a logical model call, including retries and cancellation.

    `spec` is a model already chosen for the call, such as a decision route's language model; otherwise the router
    resolves the purpose.
    """
    ensure_outside_write_transaction(purpose.value)
    n = counters.bump()  # Count both failed and successful calls.
    spec = spec or gateway.router.resolve(purpose, ctx)
    out_tokens = max_tokens if max_tokens is not None else gateway.config.limits.default_max_output_tokens
    effective_timeout = _resolve_timeout(gateway, spec.provider, timeout_s)
    m = Metering(
        gateway=gateway,
        purpose=purpose,
        ctx=ctx,
        spec=spec,
        output_model=output_model,
        max_tokens=out_tokens,
        temperature=temperature,
        timeout_s=effective_timeout,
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
    # One unified timeout governs the entire logical run (model requests, retries, and tools).
    deadline = asyncio.timeout(m.timeout_s)
    try:
        m.model = MeteredModel(build_raw_model(gateway, m), m)
        async with deadline:
            yield m
        outcome = "repaired" if m.repaired else "ok"
    except TimeoutError as exc:
        if not deadline.expired():
            raise
        logger.warning("llm call #%d exceeded %.1fs timeout", n, m.timeout_s)
        raise to_domain_error(
            ProviderTransient(spec.provider, "model turn timeout exceeded", kind="timeout"),
            model=spec.id,
            purpose=purpose.value,
        ) from exc
    except UnexpectedModelBehavior as exc:
        raise _invalid_output_error(exc, m, spec, purpose) from exc
    except (ProviderFailure, ModelAPIError, UserError) as exc:
        # The SDK can reject request preparation or report an error after a stream has opened.
        raise to_domain_error(classify(exc, spec.provider), model=spec.id, purpose=purpose.value) from exc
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
    "prompt_cache_key",
    "split_messages",
]
