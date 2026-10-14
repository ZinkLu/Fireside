"""pydantic-ai 桥（02-llm.md §4.1b，D-053）。

文本补全一律经 pydantic-ai 的模型类发出；网关保留路由、账本、限流、重试与密钥：

- ``build_raw_model``：本包内唯一构造提供方模型的地方（anthropic / openai / openai 兼容 / 离线 test）；
- ``Metering``：一次**逻辑调用**的计量会话（``Gateway.call`` 一次，或 agents 包里一个实例的一回合，
  含其中的工具循环）：调用计数、取消检查、上下文超窗兜底、限流、重试、账本一条、留档；
- ``MeteredModel``：把以上逻辑挂到 pydantic-ai ``Model.request`` 上的包装；强制 ``thinking=False``。

``pydantic_ai.models.anthropic/openai`` 与 ``pydantic_ai.providers`` 只允许在这里 import（架构测试守护）。
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncGenerator, Callable, Coroutine, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, TypeVar, overload, override
from urllib.parse import urlparse

import httpx
import httpx2
import pydantic_ai
from fireside_kernel.context import write_transaction
from fireside_kernel.errors import DomainError, ErrorCode, ProviderError, ValidationError
from fireside_kernel.ids import new_usage_id
from fireside_kernel.money import cost_from_tokens
from pydantic import BaseModel
from pydantic_ai import RunContext
from pydantic_ai.exceptions import (
    ContentFilterError,
    ModelAPIError,
    ModelHTTPError,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
    UserError,
)
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    RetryPromptPart,
    SystemPromptPart,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import Model, ModelRequestParameters, StreamedResponse
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.output import NativeOutput, OutputSpec, PromptedOutput, ToolOutput
from pydantic_ai.profiles.openai import OpenAIJsonSchemaTransformer
from pydantic_ai.settings import ModelSettings
from pydantic_ai.usage import RequestUsage

from fireside_llm import counters
from fireside_llm._providers.base import CompletionRequest
from fireside_llm._providers.test import TestAdapter, digest
from fireside_llm.errors import (
    ProviderFailure,
    ProviderRejected,
    ProviderTransient,
    ProviderUnavailable,
    to_domain_error,
)
from fireside_llm.models.spec import ModelSpec
from fireside_llm.models.tokens import estimate_messages_tokens, estimate_tokens
from fireside_llm.purposes import Purpose
from fireside_llm.retry import delay_for, pause, retry_schedule
from fireside_llm.types import CallContext, Message, Outcome, Usage, UsageRecord

if TYPE_CHECKING:
    from fireside_llm.gateway import Gateway

logger = logging.getLogger(__name__)

# 服务进程自己管 stderr；不要 pydantic-ai 的首次运行横幅
pydantic_ai.BANNER_ENABLED = False  # pyrefly: ignore[bad-assignment]  上游把开关声明成 `= True`，推断为 Literal[True]

T = TypeVar("T")

_TRANSIENT_STATUS = frozenset({408, 409, 425, 429})
#: 离线 test 模型在工具循环里会主动调用的工具（确定性地各调一次），其余工具不碰。
TEST_MODEL_TOOL_PLAN: tuple[str, ...] = ("inner_monologue",)


# ---------------------------------------------------------------- 消息互转
def flatten(messages: Sequence[ModelMessage], instructions: str | None = None) -> list[Message]:
    """pydantic-ai 消息 → 本包 ``Message``（计数、留档、离线模型的哈希种子）。不含 tool_call_id 等随机量。"""
    out: list[Message] = []
    if instructions:
        out.append(Message("system", instructions))
    for msg in messages:
        if isinstance(msg, ModelRequest):
            if msg.instructions and not instructions:
                out.append(Message("system", msg.instructions))
            out.extend(m for part in msg.parts if (m := _flatten_request_part(part)) is not None)
        else:
            out.extend(m for part in msg.parts if (m := _flatten_response_part(part)) is not None)
    return out


def _flatten_request_part(part: object) -> Message | None:
    if isinstance(part, SystemPromptPart):
        return Message("system", part.content)
    if isinstance(part, UserPromptPart):
        content = part.content if isinstance(part.content, str) else str(part.content)
        return Message("user", content)
    if isinstance(part, ToolReturnPart):
        return Message("user", f"[{part.tool_name}] {part.model_response_str()}")
    if isinstance(part, RetryPromptPart):
        return Message("user", f"[retry] {part.model_response()}")
    return None


def _flatten_response_part(part: object) -> Message | None:
    if isinstance(part, TextPart):
        return Message("assistant", part.content)
    if isinstance(part, ToolCallPart):
        return Message("assistant", f"[call {part.tool_name}] {part.args_as_json_str()}")
    return None


def split_messages(messages: Sequence[Message]) -> tuple[str | None, str | None, list[ModelMessage]]:
    """本包 ``Message`` 列表 → (instructions, 最后一条 user 提示, 之前的历史)。"""
    system = [m.content for m in messages if m.role == "system"]
    rest = [m for m in messages if m.role != "system"]
    prompt: str | None = None
    if rest and rest[-1].role == "user":
        prompt = rest[-1].content
        rest = rest[:-1]
    history: list[ModelMessage] = []
    for m in rest:
        if m.role == "assistant":
            history.append(ModelResponse(parts=[TextPart(content=m.content)]))
        else:
            history.append(ModelRequest(parts=[UserPromptPart(content=m.content)]))
    return ("\n\n".join(system) or None), prompt, history


def response_text(resp: ModelResponse) -> str:
    """一条响应的可读文本（留档用）：文本段 + 工具调用参数；thinking 一律不要。"""
    parts: list[str] = []
    for p in resp.parts:
        if isinstance(p, TextPart):
            parts.append(p.content)
        elif isinstance(p, ToolCallPart):
            parts.append(f"[call {p.tool_name}] {p.args_as_json_str()}")
    return "\n".join(parts)


# ---------------------------------------------------------------- 输出模式
@overload
def output_spec[T: BaseModel](schema: type[T], spec: ModelSpec) -> OutputSpec[T]: ...
@overload
def output_spec(schema: None, spec: ModelSpec) -> OutputSpec[str]: ...
@overload
def output_spec[T: BaseModel](schema: type[T] | None, spec: ModelSpec) -> OutputSpec[T] | OutputSpec[str]: ...
def output_spec[T: BaseModel](schema: type[T] | None, spec: ModelSpec) -> OutputSpec[T] | OutputSpec[str]:
    """按模型能力选输出模式：OpenAI 系 + json_schema → 原生；有 tools → 工具；否则 → 提示词 + 后校验。"""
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


def supports_tools(spec: ModelSpec) -> bool:
    return "tools" in spec.capabilities


# ---------------------------------------------------------------- 异常分类
def classify(exc: BaseException, provider: str) -> ProviderFailure | None:
    """pydantic-ai / SDK / 传输层异常 → 本包的三类；不认识的返回 None（原样上抛）。"""
    if isinstance(exc, ProviderFailure):
        return exc
    if isinstance(exc, ContentFilterError):
        return ProviderRejected(provider, str(exc), reason="content_policy")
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
        kind = "timeout" if "timeout" in text.lower() or "timed out" in text.lower() else "unreachable"
        return ProviderTransient(provider, text, kind=kind)
    if isinstance(exc, httpx2.TimeoutException | httpx.TimeoutException):
        return ProviderTransient(provider, str(exc), kind="timeout")
    if isinstance(exc, httpx2.TransportError | httpx.TransportError):
        return ProviderTransient(provider, str(exc), kind="unreachable")
    return None


def _retry_after(exc: ModelHTTPError) -> float | None:
    return exc.retry_after


# ---------------------------------------------------------------- 计量会话
@dataclass
class Metering:
    """一次逻辑调用。``model`` 交给 pydantic-ai；``finish`` 写一条账本记录。"""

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
    requests: int = 0
    repaired: bool = False
    checked_window: bool = False
    last_messages: list[Message] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)
    retry_notes: list[str] = field(default_factory=list)
    started: float = field(default_factory=time.monotonic)
    usage: Usage | None = None
    _closers: list[Callable[[], Coroutine[Any, Any, None]]] = field(default_factory=list)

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
        return output_spec(schema, self.spec)

    @property
    def supports_tools(self) -> bool:
        return supports_tools(self.spec)

    # -- MeteredModel 回调
    def before_request(self, messages: list[ModelMessage], params: ModelRequestParameters) -> None:
        cancel = self.ctx.cancel_check
        if cancel is not None:
            cancel()
        flat = flatten(messages)
        self.last_messages = flat
        if any(isinstance(p, RetryPromptPart) for m in messages[-1:] if isinstance(m, ModelRequest) for p in m.parts):
            self.repaired = True
            self.retry_notes.extend(
                p.model_response()
                for p in messages[-1].parts  # type: ignore[union-attr]
                if isinstance(p, RetryPromptPart)
            )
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
                "这一轮内容太长，超出了服务的可用范围",
                {
                    "reason": "context_overflow",
                    "est_in": est_in,
                    "window": self.spec.context_window,
                    "model": self.spec.id,
                },
            )

    def after_response(self, resp: ModelResponse) -> None:
        self.requests += 1
        self.tokens_in += resp.usage.input_tokens or 0
        self.tokens_out += resp.usage.output_tokens or 0
        if any(isinstance(p, ThinkingPart) for p in resp.parts):
            logger.info("model returned thinking parts for %s; they are dropped (thinking is disabled)", self.purpose)
        self.outputs.append(response_text(resp))

    async def with_retry(self, fn: Callable[[], Coroutine[Any, Any, T]]) -> T:
        gw = self.gateway
        schedule = retry_schedule(gw.retry_policy, gw.rng)
        attempt = 0
        while True:
            try:
                return await fn()
            except DomainError:
                raise
            except Exception as exc:  # noqa: BLE001 - 分类后决定重试或翻译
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

    # -- 收尾
    async def finish(self, outcome: Outcome) -> Usage:
        latency_ms = int((time.monotonic() - self.started) * 1000)
        spec = self.spec
        cost = cost_from_tokens(self.tokens_in, spec.price_in) + cost_from_tokens(self.tokens_out, spec.price_out)
        usage = Usage(
            tokens_in=self.tokens_in,
            tokens_out=self.tokens_out,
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
            modality="text",
            tokens_in=self.tokens_in,
            tokens_out=self.tokens_out,
            units=self.tokens_in + self.tokens_out,
            unit_kind="tokens",
            cost_usd_micros=cost,
            cost_unknown=usage.cost_unknown,
            latency_ms=latency_ms,
            world_id=ctx.world_id,
            channel_id=ctx.channel_id,
            branch_id=ctx.branch_id,
            act_id=ctx.act_id,
            run_id=ctx.run_id,
            seat_id=ctx.seat_id,
            job_id=ctx.job_id,
            trace_id=ctx.trace_id or trace_id_var.get(),
        )
        await self.gateway.ledger.safe_record(rec)
        if self.gateway.config.keep_prompts:
            await asyncio.to_thread(self.gateway._keep_prompt, rec, self.last_messages, self.outputs)
        self.usage = usage
        logger.info(
            "llm call #%d done purpose=%s model=%s outcome=%s requests=%d tokens=%d/%d",
            self.n,
            self.purpose,
            spec.id,
            outcome,
            self.requests,
            self.tokens_in,
            self.tokens_out,
        )
        return usage

    async def aclose(self) -> None:
        for close in self._closers:
            try:
                await close()
            except Exception:  # noqa: BLE001
                logger.debug("closing http client failed", exc_info=True)


@dataclass(init=False)
class MeteredModel(WrapperModel):
    """每次请求：取消检查 → 超窗兜底 → 限流 → 重试 → 计量。thinking 强制关闭。"""

    metering: Metering

    def __init__(self, wrapped: Model, metering: Metering) -> None:
        super().__init__(wrapped)
        self.metering = metering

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
        settings: ModelSettings = {**(model_settings or {}), "thinking": False}
        if self.wrapped.system == "deepseek":
            # DeepSeek uses this body field, not OpenAI's reasoning_effort, to disable thinking.
            extra_body = settings.get("extra_body")
            settings["extra_body"] = {
                **(extra_body if isinstance(extra_body, dict) else {}),
                "thinking": {"type": "disabled"},
            }
        async with m.gateway.limiter.slot(m.spec.provider):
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
        settings: ModelSettings = {**(model_settings or {}), "thinking": False}
        if self.wrapped.system == "deepseek":
            extra_body = settings.get("extra_body")
            settings["extra_body"] = {
                **(extra_body if isinstance(extra_body, dict) else {}),
                "thinking": {"type": "disabled"},
            }
        async with m.gateway.limiter.slot(m.spec.provider), AsyncExitStack() as stack:
            # 只重试打开流；首个增量之后不得重试，否则会重复输出与计费。
            stream = await m.with_retry(
                lambda: stack.enter_async_context(
                    self.wrapped.request_stream(messages, settings, model_request_parameters, run_context)
                )
            )
            try:
                yield stream
            finally:
                m.after_response(stream.get())


# ---------------------------------------------------------------- 离线 test 模型
class _TestModelFunction:
    """离线、确定性：工具计划里的工具各调一次，然后用 ``TestAdapter`` 产出最终输出（故障注入同源）。"""

    def __init__(self, metering: Metering) -> None:
        self.m = metering
        self.adapter = TestAdapter()

    def __call__(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        m = self.m
        flat = flatten(messages, info.instructions)
        called = {
            p.tool_name
            for msg in messages
            if isinstance(msg, ModelRequest)
            for p in msg.parts
            if isinstance(p, ToolReturnPart)
        }
        plan = [t for t in info.function_tools if t.name in TEST_MODEL_TOOL_PLAN and t.name not in called]
        if plan:
            seed = digest(flat)
            tool = plan[0]
            args = _args_for(tool.parameters_json_schema, seed)
            logger.debug("test model calls tool %s args=%s", tool.name, args)
            return ModelResponse(
                parts=[ToolCallPart(tool_name=tool.name, args=args)],
                usage=RequestUsage(input_tokens=estimate_messages_tokens(flat), output_tokens=8),
                model_name=m.spec.id,
            )
        structured = bool(info.output_tools) or info.model_request_parameters.output_object is not None
        last = messages[-1] if messages else None
        repair = isinstance(last, ModelRequest) and any(isinstance(p, RetryPromptPart) for p in last.parts)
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
        res = self.adapter.complete(req)
        usage = RequestUsage(input_tokens=res.tokens_in, output_tokens=res.tokens_out)
        if info.output_tools:
            try:
                parsed = json.loads(res.text)
            except ValueError:
                parsed = None
            if isinstance(parsed, dict):
                return ModelResponse(
                    parts=[ToolCallPart(tool_name=info.output_tools[0].name, args=res.text)],
                    usage=usage,
                    model_name=m.spec.id,
                )
        return ModelResponse(parts=[TextPart(content=res.text)], usage=usage, model_name=m.spec.id)

    async def stream(
        self, messages: list[ModelMessage], info: AgentInfo
    ) -> AsyncGenerator[str | dict[int, DeltaToolCall]]:
        response = self(messages, info)
        for index, part in enumerate(response.parts):
            if isinstance(part, TextPart):
                for offset in range(0, len(part.content), 12):
                    yield part.content[offset : offset + 12]
            elif isinstance(part, ToolCallPart):
                yield {index: DeltaToolCall(name=part.tool_name, json_args="")}
                args = part.args_as_json_str()
                for offset in range(0, len(args), 12):
                    yield {index: DeltaToolCall(json_args=args[offset : offset + 12])}


def _args_for(schema: dict[str, Any], seed: int) -> dict[str, Any]:
    """按参数 schema 造确定性参数：必填字符串给一个短语，整数给 1，其余省略。"""
    out: dict[str, Any] = {}
    props = schema.get("properties", {}) or {}
    for name in schema.get("required", []) or []:
        kind = (props.get(name) or {}).get("type")
        if kind == "string":
            out[name] = ("此刻", "眼前这个人", "刚才那句话")[seed % 3]
        elif kind == "integer":
            out[name] = 1
        elif kind == "boolean":
            out[name] = False
    return out


# ---------------------------------------------------------------- 提供方模型构造
class _DeepSeekBetaJsonSchemaTransformer(OpenAIJsonSchemaTransformer):
    """Beta strict 的结构约束；长度限制留作提示，仍由原始 Pydantic 模型校验。"""

    def __init__(self, schema: dict[str, Any], *, strict: bool | None = None) -> None:
        super().__init__(schema, strict=strict)
        self.prefer_inlined_defs = True
        # The OpenAI root-ref rewrite would reinsert the untransformed definition after inlining.
        self.root_ref = None

    @override
    def _walk_def(self, key: str, siblings: dict[str, Any]) -> dict[str, Any]:
        definition = self.defs.get(key)
        if definition is None:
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
    """显式 beta 端点要求普通工具及输出工具全部 strict，不能逐工具退回非 strict。"""

    @override
    def customize_request_parameters(self, model_request_parameters: ModelRequestParameters) -> ModelRequestParameters:
        model_request_parameters = replace(
            model_request_parameters,
            function_tools=[replace(tool, strict=True) for tool in model_request_parameters.function_tools],
            output_tools=[replace(tool, strict=True) for tool in model_request_parameters.output_tools],
        )
        return super().customize_request_parameters(model_request_parameters)


class SyncTransportBridge(httpx2.AsyncBaseTransport):
    """把同步 ``httpx`` 传输（测试里的 MockTransport）桥成 ``httpx2`` 异步传输。仅供注入使用。"""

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


def build_raw_model(gateway: Gateway, m: Metering) -> Model:
    """按 ``ModelSpec`` 构造 pydantic-ai 模型（每次逻辑调用一个，HTTP 客户端在会话结束时关闭）。"""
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
        from openai import AsyncOpenAI
        from pydantic_ai.providers.openai import OpenAIProvider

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
            return model_class(
                spec.api_model,
                provider=DeepSeekProvider(openai_client=oa),
                profile=profile,
            )
        return OpenAIChatModel(spec.api_model, provider=OpenAIProvider(openai_client=oa))
    plugin = gateway.adapters.plugins.get(provider)
    if plugin is not None:
        return plugin.model_factory(gateway.adapters.plugin_context, spec, m)
    raise ProviderError(
        ErrorCode.E_PROVIDER_UNAVAILABLE,
        f"未配置的提供方：{provider}",
        provider=provider,
        reason="unknown_provider",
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
    """一次逻辑调用的计量会话（见模块文档）。会话内抛出的异常被翻译成 ``DomainError``；账本一定写一条。"""
    ensure_outside_write_transaction(purpose.value)
    n = counters.bump()  # 无论成败都计数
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
        "llm call #%d purpose=%s model=%s schema=%s run=%s act=%s seat=%s",
        n,
        purpose,
        spec.id,
        output_model.__name__ if output_model else None,
        ctx.run_id,
        ctx.act_id,
        ctx.seat_id,
    )
    outcome: Outcome = "failed"
    try:
        try:
            m.model = MeteredModel(build_raw_model(gateway, m), m)
        except ProviderFailure as exc:
            raise to_domain_error(exc, model=spec.id, purpose=purpose.value) from exc
        yield m
        outcome = "repaired" if m.repaired else "ok"
    except UnexpectedModelBehavior as exc:
        logger.error("model output invalid for %s after repair: %s", purpose, exc)
        errors = [*m.retry_notes, str(exc)][-10:]
        raise ProviderError(
            ErrorCode.E_MODEL_OUTPUT_INVALID,
            "返回的内容不符合要求的结构",
            provider=spec.provider,
            model=spec.id,
            purpose=purpose.value,
            errors=errors,
        ) from exc
    except UsageLimitExceeded as exc:
        logger.warning("usage limit exceeded for %s: %s", purpose, exc)
        raise ProviderError(
            ErrorCode.E_MODEL_OUTPUT_INVALID,
            "没有在限定的步数内得到结果",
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
    """模型调用不得发生在写事务里（CONVENTIONS §3）：写事务持有 SQLite 写锁，模型一跑就是几十秒。"""
    if write_transaction.get():
        raise RuntimeError(f"model call ({what}) inside a write transaction; precompute it before @transaction")


__all__ = [
    "MeteredModel",
    "Metering",
    "flatten",
    "metered",
    "output_spec",
    "split_messages",
    "supports_tools",
]
