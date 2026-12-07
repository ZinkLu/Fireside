"Native pydantic-ai tool loop, streaming and history compaction."

from __future__ import annotations

import inspect
import logging
from collections.abc import AsyncIterable, Callable
from dataclasses import replace
from typing import Any, cast, override

from pydantic import BaseModel
from pydantic_ai import Agent, ModelRetry, RunContext, Tool, ToolOutput, capture_run_messages
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import (
    AgentStreamEvent,
    CompactionPart,
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    TextPart,
    ThinkingPart,
    ToolCallPart,
)
from pydantic_ai.usage import UsageLimits
from pydantic_ai_harness.compaction import (
    ClearToolResults,
    SummarizingCompaction,
    TieredCompaction,
    compact_now,
    estimate_context_tokens,
)
from pydantic_ai_harness.tool_output_limits import (
    GREP_TOOL_NAME,
    READ_TOOL_NAME,
    Band,
    Spill,
    ToolOutputLimits,
    Truncate,
)

from fireside.agents.config import AgentsConfig
from fireside.agents.loop import CompactionRequest, LoopCapture, LoopRequest, LoopResult, LoopTool, PrefixedToolNames
from fireside.agents.tool_host import ToolHost
from fireside.agents.tools import TurnDeps
from fireside.llm._pai import Metering, ensure_outside_write_transaction, native_history
from fireside.llm.gateway import Gateway
from fireside.llm.models.tokens import estimate_tokens
from fireside.llm.streaming import forward_output
from fireside.models.agents import HarnessSettings

logger = logging.getLogger(__name__)

_SPILL_TOOLS: frozenset[str] = frozenset({READ_TOOL_NAME, GREP_TOOL_NAME})

#: Background compaction keeps sessions below the configured threshold; in-run compaction only prevents an overflow.
OVERFLOW_FRACTION = 0.95

SUMMARY_PROMPT = """Summarize the ongoing session for its controller. Retain concrete decisions, unresolved actions,
rules and names in the language of the table. {focus}

<messages>
{messages}
</messages>"""


class TurnSpillStore:
    "Keep spilled results available for the duration of the turn."

    def __init__(self) -> None:
        self._data: dict[str, bytes] = {}

    def __bool__(self) -> bool:
        return bool(self._data)

    async def write(self, key: str, data: bytes) -> str:
        self._data[key] = data
        logger.debug("tool output spilled key=%s bytes=%d", key, len(data))
        return key

    async def read(self, handle: str) -> bytes:
        try:
            return self._data[handle]
        except KeyError:
            raise FileNotFoundError(handle) from None


class SessionSummary(SummarizingCompaction[TurnDeps]):
    """Restore the seat's exact durable records alongside the native history summary."""

    @override
    async def compact(self, messages: list[ModelMessage], ctx: RunContext[TurnDeps]) -> list[ModelMessage]:
        compacted = await super().compact(messages, ctx)
        if compacted == messages or not ctx.deps or not ctx.deps.private_records:
            return compacted
        records = await ctx.deps.private_records()
        if records:
            for index, message in enumerate(compacted):
                if isinstance(message, ModelRequest) and any(isinstance(p, CompactionPart) for p in message.parts):
                    parts = [
                        replace(p, content=f"{p.content}\n\nCurrent private records\n{records}")
                        if isinstance(p, CompactionPart) and p.content
                        else p
                        for p in message.parts
                    ]
                    compacted[index] = replace(message, parts=parts)
                    break
        return compacted


def _summarizer(
    config: HarnessSettings, tokenizer: Callable[[str], int] | None, role: str
) -> SummarizingCompaction[TurnDeps]:
    return SessionSummary(
        keep_messages=config.compact_keep_messages,
        summary_prompt=SUMMARY_PROMPT.replace(
            "{focus}",
            "Track who knows each secret and preserve rulings."
            if role == "gm"
            else "Track your own witnessed events, beliefs, alliances and intentions.",
        ),
        tokenizer=tokenizer,
    )


def build_capabilities(
    config: HarnessSettings,
    *,
    context_window: int,
    supports_tools: bool,
    has_tools: bool = True,
    spill_store: TurnSpillStore | None = None,
    tokenizer: Callable[[str], int] | None = estimate_tokens,
    role: str = "gm",
) -> list[AbstractCapability[TurnDeps]]:
    """Configure spill and an overflow guard for the selected model's real context window.

    Regular compaction runs in the background between turns; the in-run tiers only fire when a single turn would
    otherwise overflow the context window.
    """
    caps: list[AbstractCapability[TurnDeps]] = []
    if supports_tools and has_tools and config.spill:
        spill = Spill(preview_chars=config.spill_preview_chars, then=Truncate(max_chars=config.spill_over_chars))
        store = spill_store if spill_store is not None else TurnSpillStore()
        caps.append(ToolOutputLimits(bands=[Band(over=config.spill_over_chars, action=spill)], store=store))
    if config.compact:
        caps.append(
            TieredCompaction(
                tiers=[
                    ClearToolResults(keep_pairs=config.compact_keep_tool_pairs, tokenizer=tokenizer),
                    _summarizer(config, tokenizer, role),
                ],
                target_fraction=max(config.compact_target_fraction, OVERFLOW_FRACTION),
                context_window=context_window,
                tokenizer=tokenizer,
            )
        )
    return caps


def _strip_thinking(messages: list[ModelMessage]) -> list[ModelMessage]:
    "Remove private reasoning from a stored trace."
    out: list[ModelMessage] = []
    for m in messages:
        if isinstance(m, ModelResponse) and any(isinstance(p, ThinkingPart) for p in m.parts):
            m = replace(m, parts=[p for p in m.parts if not isinstance(p, ThinkingPart)])
        out.append(m)
    return out


def _portable(messages: list[ModelMessage]) -> list[ModelMessage]:
    portable: list[ModelMessage] = []
    for message in messages:
        if isinstance(message, ModelResponse):
            parts = [
                replace(p, id=None, provider_name=None, provider_details=None)
                for p in message.parts
                if isinstance(p, (TextPart, ToolCallPart))
            ]
            if not parts:
                continue
            message = replace(
                message,
                parts=parts,
                provider_name=None,
                provider_url=None,
                canonical_system=None,
                failed_attempts=[],
                provider_details=None,
                provider_response_id=None,
            )
        portable.append(message)
    return portable


def bind_tools(host: ToolHost) -> list[Tool[TurnDeps]]:
    "Bind the turn's tools to the pydantic-ai agent."

    def bind(tool: LoopTool) -> Tool[TurnDeps]:
        async def call(**kwargs: object) -> str:
            reply = await host.call(tool.name, kwargs)
            return reply.text

        return Tool.from_schema(
            call,
            name=tool.name,
            description=tool.description or None,
            json_schema=dict(tool.parameters),
            sequential=True,
        )

    return [bind(t) for t in host.tools if not t.terminal]


def terminal_output(host: ToolHost, tool: LoopTool) -> ToolOutput[str]:
    """A successful terminal tool returns the run result without a further model request."""

    async def submit(**kwargs: object) -> str:
        reply = await host.call(tool.name, kwargs)
        if reply.is_error:
            raise ModelRetry(reply.text)
        return reply.text

    signature = inspect.signature(tool.func, eval_str=True)
    params = list(signature.parameters.values())[1:]
    vars(submit)["__signature__"] = signature.replace(parameters=params, return_annotation=str)
    submit.__annotations__ = {p.name: p.annotation for p in params} | {"return": str}
    return ToolOutput(submit, name=tool.name, description=tool.description, sequential=True)


class PydanticAiLoop:
    "Run a metered tool loop through the model gateway."

    name = "pydantic_ai"
    tool_names = PrefixedToolNames()

    def __init__(self, gateway: Gateway, *, config: AgentsConfig | None = None) -> None:
        self.gateway = gateway
        self.config = config or AgentsConfig()

    async def run[OutT: BaseModel | str](self, request: LoopRequest[OutT], capture: LoopCapture) -> LoopResult[OutT]:
        ensure_outside_write_transaction(request.purpose)
        deps = request.deps
        host = ToolHost.for_request(request)
        captured: list[ModelMessage] = []
        messages: list[ModelMessage] = []
        output: OutT | None = None
        meter: Metering | None = None
        try:
            schema = request.output_type if issubclass(request.output_type, BaseModel) else None
            with capture_run_messages() as captured:
                async with self.gateway.metered(
                    request.purpose, request.ctx, output_model=schema, max_tokens=request.max_tokens
                ) as m:
                    meter = m
                    has_tools = bool(request.tools) and request.max_tool_calls > 0
                    spill_store = TurnSpillStore() if m.supports_tools and has_tools and request.harness.spill else None
                    capabilities = build_capabilities(
                        request.harness,
                        context_window=m.spec.context_window,
                        supports_tools=m.supports_tools,
                        has_tools=has_tools,
                        spill_store=spill_store,
                        role=deps.role,
                    )
                    terminal = [terminal_output(host, t) for t in host.tools if t.terminal and m.supports_tools]
                    agent: Agent[TurnDeps, OutT] = Agent(
                        m.model,
                        output_type=cast(Any, [str, *terminal] if terminal else m.output_spec(schema)),
                        instructions=request.instructions,
                        deps_type=TurnDeps,
                        tools=bind_tools(host) if (m.supports_tools and has_tools) else [],
                        capabilities=[m.capability, *capabilities],
                        retries={"tools": 1, "output": 1},
                        end_strategy="exhaustive",
                        name=request.name,
                    )
                    if deps.completion_check is not None:
                        check = deps.completion_check

                        @agent.output_validator
                        async def verify_completion(output: OutT) -> OutT:
                            if feedback := await check():
                                raise ModelRetry(feedback)
                            return output

                    limits = UsageLimits(request_limit=request.max_tool_calls + 3)

                    async def observe(_: RunContext[TurnDeps], events: AsyncIterable[AgentStreamEvent]) -> None:
                        await _stream_output(request, events)

                    history = (
                        ModelMessagesTypeAdapter.validate_json(request.history_json) if request.history_json else []
                    )
                    history.extend(native_history(request.history))
                    if request.previous_model and request.previous_model != m.spec.id:
                        history = _portable(history)
                    result = await agent.run(
                        request.prompt,
                        deps=deps,
                        message_history=history,
                        model_settings=m.settings,
                        usage_limits=limits,
                        event_stream_handler=observe if request.on_output is not None else None,
                    )
                    output = result.output
                    messages = result.all_messages()
        finally:
            # The meter records usage on exit, including failed requests.
            if meter is not None:
                capture.usage = meter.usage
            seen = messages or list(captured)
            capture.requests = meter.requests if meter else 0
            capture.messages_json = self._serialize(seen)
        if output is None:  # pragma: no cover - failure is raised above
            raise RuntimeError(f"loop {self.name} finished without output")
        return LoopResult(
            output=output,
            requests=capture.requests,
            usage=capture.usage,
            messages_json=capture.messages_json,
            session_json=ModelMessagesTypeAdapter.dump_json(messages).decode() if request.ctx.seat_id else None,
        )

    def session_tokens(self, session_json: str) -> int:
        "Estimate the next request a stored session produces, anchored on provider-reported usage."
        history = ModelMessagesTypeAdapter.validate_json(session_json) if session_json else []
        return estimate_context_tokens(history, estimate_tokens)

    async def compact(self, request: CompactionRequest, capture: LoopCapture) -> str:
        "Summarize a stored session with the role's summarizer, outside any write transaction."
        ensure_outside_write_transaction(request.purpose)
        meter: Metering | None = None
        try:
            async with self.gateway.metered(request.purpose, request.ctx) as m:
                meter = m
                history = ModelMessagesTypeAdapter.validate_json(request.session_json)
                compacted = await compact_now(
                    _summarizer(request.harness, estimate_tokens, request.deps.role),
                    history,
                    model=m.model,
                    deps=request.deps,
                    conversation_id=request.name,
                    tokenizer=estimate_tokens,
                )
        finally:
            if meter is not None:
                capture.usage = meter.usage
                capture.requests = meter.requests
        return ModelMessagesTypeAdapter.dump_json(compacted).decode()

    def _serialize(self, messages: list[ModelMessage]) -> str | None:
        if not self.config.keep_messages or not messages:
            return None
        try:
            kept = messages if self.config.keep_thinking else _strip_thinking(messages)
            return ModelMessagesTypeAdapter.dump_json(kept).decode("utf-8")
        except Exception:  # noqa: BLE001 - trace serialization is best effort
            logger.warning("could not serialize agent messages for trace", exc_info=True)
            return None


async def _stream_output(request: LoopRequest[Any], events: AsyncIterable[AgentStreamEvent]) -> None:
    if request.on_output is not None:
        await forward_output(events, request.on_output, check=request.deps.check_cancel)


__all__ = [
    "SUMMARY_PROMPT",
    "PydanticAiLoop",
    "TurnSpillStore",
    "bind_tools",
    "build_capabilities",
]
