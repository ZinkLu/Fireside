"Native pydantic-ai tool loop, streaming and history compaction."

from __future__ import annotations

import itertools
import logging
from collections.abc import AsyncIterable, Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass, replace
from functools import partial
from typing import Any, cast, override

from pydantic import BaseModel
from pydantic_ai import Agent, ModelRetry, RunContext, Tool, ToolFailed, capture_run_messages
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import (
    AgentStreamEvent,
    CachePoint,
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    ModelResponsePart,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    UserContent,
    UserPromptPart,
)
from pydantic_ai.models import Model, ModelRequestContext
from pydantic_ai.settings import ModelSettings
from pydantic_ai.toolsets import DynamicToolset, FunctionToolset
from pydantic_ai.usage import UsageLimits
from pydantic_ai_harness.tool_output_limits import Band, Spill, ToolOutputLimits, Truncate

from fireside_agents.compaction import WindowStore
from fireside_agents.config import AgentsConfig
from fireside_agents.loop import (
    Commit,
    Conversation,
    LoopAgent,
    LoopCapture,
    LoopRequest,
    LoopResult,
    LoopTool,
    PrefixedToolNames,
    TextPartKey,
)
from fireside_agents.loops.async_compaction import AsyncCompaction, CompactionSettings, resume_prompt
from fireside_agents.tool_host import ToolHost
from fireside_agents.tools import TurnDeps
from fireside_llm._pai import Metering, ensure_outside_write_transaction, native_history
from fireside_llm.gateway import Gateway
from fireside_llm.streaming import forward_output
from fireside_models.agents import AgentTrace, ConversationWindow, HarnessSettings
from fireside_models.llm import ModelSpec

logger = logging.getLogger(__name__)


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

    def clear(self) -> None:
        """Forget every spilled result, so a long-lived agent starts each run with an empty store."""
        self._data.clear()


class ResponseObserver(AbstractCapability[TurnDeps]):
    """Report the text parts of each complete model response of the run, before the run acts on the response.

    It sees every response once, streamed or not, before an output validator runs on it.
    """

    def __init__(self, observe: Callable[[tuple[str, ...]], None]) -> None:
        self._observe = observe

    @override
    async def after_model_request(
        self, ctx: RunContext[TurnDeps], *, request_context: ModelRequestContext, response: ModelResponse
    ) -> ModelResponse:
        self._observe(tuple(part.content for part in response.parts if isinstance(part, TextPart)))
        return response


def build_capabilities(
    config: HarnessSettings,
    *,
    has_tools: bool = True,
    spill_store: TurnSpillStore | None = None,
) -> list[AbstractCapability[TurnDeps]]:
    """Spill oversized tool results to a store available throughout the run."""
    if not has_tools or not config.spill:
        return []
    spill = Spill(preview_chars=config.spill_preview_chars, then=Truncate(max_chars=config.spill_over_chars))
    store = spill_store if spill_store is not None else TurnSpillStore()
    return [ToolOutputLimits(bands=[Band(over=config.spill_over_chars, action=spill)], store=store)]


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


def _user_prompt(request: LoopRequest[Any]) -> str | list[UserContent]:
    """The run's user prompt. An ephemeral prompt follows the prompt behind a cache point that ends the prompt, so
    the cached prefix stops before it."""
    if not request.ephemeral_prompt:
        return request.prompt
    return [request.prompt, CachePoint(), request.ephemeral_prompt]


def _cap_empty_thinking(messages: list[ModelMessage], *, max_empty: int = 2) -> list[ModelMessage]:
    """Normalize degenerate empty encrypted reasoning turns (e.g. OpenAI Responses post-handoff turns).

    - A response with ONLY empty ThinkingParts (no TextPart, no ToolCallPart) is replaced by a minimal
      non-published closing text (`TextPart("Done.")`) so the model never enters a cascading empty-thinking
      or phantom-tool loop on subsequent turns.
    - Normal responses with <= max_empty empty thinking parts stay byte-identical so prompt caching is unaffected.
    """
    changed = False
    out: list[ModelMessage] = []
    for message in messages:
        if isinstance(message, ModelResponse):
            empty_count = sum(1 for p in message.parts if isinstance(p, ThinkingPart) and not p.content)
            if empty_count and empty_count == len(message.parts):
                changed = True
                message = replace(message, parts=[TextPart(content="Done.")])
            elif empty_count > max_empty:
                changed = True
                kept_parts: list[ModelResponsePart] = []
                seen_empty = 0
                for p in message.parts:
                    if isinstance(p, ThinkingPart) and not p.content:
                        if seen_empty < max_empty:
                            kept_parts.append(p)
                            seen_empty += 1
                    else:
                        kept_parts.append(p)
                message = replace(message, parts=kept_parts)
        out.append(message)
    return out if changed else messages


def _durable(messages: list[ModelMessage], request: LoopRequest[Any]) -> list[ModelMessage]:
    """The run's messages as its session keeps them: the user prompt it sent goes back to the bare prompt, without
    the cache point and the ephemeral prompt after it, so the next run repeats this prompt exactly as it was cached."""
    messages = _cap_empty_thinking(messages)
    sent = _user_prompt(request)
    if isinstance(sent, str):
        return messages
    kept: list[ModelMessage] = []
    for message in messages:
        if isinstance(message, ModelRequest):
            parts = [
                replace(part, content=request.prompt)
                if isinstance(part, UserPromptPart) and not isinstance(part.content, str) and list(part.content) == sent
                else part
                for part in message.parts
            ]
            if parts != message.parts:
                message = replace(message, parts=parts)
        kept.append(message)
    return kept


def _run_settings(request: LoopRequest[Any], settings: ModelSettings) -> ModelSettings:
    """The run's model settings. A tool choice other than auto keeps every tool in the request, so its prefix is
    unchanged, and only tells the provider how the model may use them."""
    if request.tool_choice != "auto":
        settings["tool_choice"] = request.tool_choice
    return settings


def bind_tools(host: ToolHost) -> list[Tool[TurnDeps]]:
    """Bind the turn's tools with their advertised root schemas; the tool host validates each call once."""

    def bind(tool: LoopTool) -> Tool[TurnDeps]:
        async def call(ctx: RunContext[TurnDeps], **kwargs: object) -> str:
            reply = await host.call(tool.name, kwargs, call_id=ctx.tool_call_id)
            if reply.is_error:
                # The provider's error channel carries the original failure; it spends no retry.
                raise ToolFailed(reply.text)
            return reply.text

        return Tool.from_schema(
            call,
            name=tool.name,
            description=tool.description or None,
            json_schema=tool.parameters,
            takes_ctx=True,
            sequential=True,
        )

    return [bind(t) for t in host.tools]


#: The tools of the run in progress. A long-lived agent lists them where an agent's own tools go, ahead of the tools
#: its capabilities add, so every request advertises the catalogue in the order a fresh agent would.
_RUN_TOOLS: ContextVar[FunctionToolset[TurnDeps] | None] = ContextVar("fireside_run_tools", default=None)


def _run_tools(_: RunContext[TurnDeps]) -> FunctionToolset[TurnDeps] | None:
    return _RUN_TOOLS.get()


async def _check_completion[T](ctx: RunContext[TurnDeps], output: T) -> T | str:
    """Send incomplete work back to the model. Only a successful completion check permits a text run to end without
    final text; normalize that ending to the loop's string output contract."""
    check = ctx.deps.completion_check
    if check is not None and (feedback := await check()):
        raise ModelRetry(feedback)
    if output is None:
        if check is None:
            raise ModelRetry("Return a text response or call a tool.")
        return ""
    return output


@dataclass(frozen=True)
class _Build:
    """What a long-lived agent was built for; a run that differs in any of it rebuilds the agent first."""

    name: str
    instructions: str
    schema: type[BaseModel] | None
    harness: HarnessSettings
    has_tools: bool
    spec: ModelSpec


class PydanticAiAgent:
    """A long-lived pydantic-ai agent of one conversation.

    It holds one `pydantic_ai.Agent`: the gateway's shared model for the conversation, the frozen instructions, the
    metering observer, the spill limits and a completion check read from each run's
    dependencies. It loads its window from storage for each run and stages its publication with the result.
    Each run brings its own settings, limits and tools through a toolset
    that stands where the agent's own tools would, and its response observer as a run capability. A run whose
    instructions, output, harness, tool use or model differ from what the agent was built for rebuilds it first, so an
    edited role template or a reconfigured provider takes effect on the next run.
    """

    def __init__(self, loop: PydanticAiLoop, conversation: Conversation | None = None) -> None:
        self._loop = loop
        self._conversation = conversation
        if conversation is not None and loop.windows is None:
            raise RuntimeError("A native conversation requires a window store.")
        self._compaction = (
            AsyncCompaction(conversation, loop.windows, loop.gateway, loop.record)
            if conversation is not None and conversation.spawn is not None and loop.windows is not None
            else None
        )
        self._closed = False
        self._agent: Agent[TurnDeps, Any] | None = None
        self._built: _Build | None = None
        self._model: Model | None = None
        # Spilled tool results live for one run: the store is emptied before and after each.
        self._spills = TurnSpillStore()

    async def run[OutT: BaseModel | str](self, request: LoopRequest[OutT], capture: LoopCapture) -> LoopResult[OutT]:
        if self._closed:
            raise RuntimeError("The conversation is closed.")
        gateway = self._loop.gateway
        ensure_outside_write_transaction(request.purpose)
        deps = request.deps
        captured: list[ModelMessage] = []
        messages: list[ModelMessage] = []
        output: OutT | None = None
        meter: Metering | None = None
        if request.tools:
            # A tool-requiring run never starts on a model without native tool calling: no request, no ledger row.
            gateway.require_tools(gateway.resolve_model(request.purpose, request.ctx))
        conversation, store = self._conversation, self._loop.windows
        compaction = self._compaction
        revision = compaction.revision if compaction else 0
        previous = await store.load(conversation.key) if store is not None and conversation is not None else None
        tools = _RUN_TOOLS.set(FunctionToolset(bind_tools(ToolHost.for_request(request))))
        self._spills.clear()
        try:
            schema = request.output_type if issubclass(request.output_type, BaseModel) else None
            with capture_run_messages() as captured:
                async with gateway.metered(
                    request.purpose, request.ctx, output_model=schema, max_tokens=request.max_tokens
                ) as m:
                    meter = m
                    agent = self._agent_for(request, m, schema)
                    limits = UsageLimits(request_limit=request.max_tool_calls + 3)
                    streams = itertools.count()

                    async def observe(_: RunContext[TurnDeps], events: AsyncIterable[AgentStreamEvent]) -> None:
                        await _stream_output(request, events, next(streams))

                    history = (
                        _cap_empty_thinking(ModelMessagesTypeAdapter.validate_json(previous.messages_json))
                        if previous
                        else []
                    )
                    request = resume_prompt(history, request)
                    history.extend(native_history(request.history))
                    if previous and previous.model_id != m.spec.id:
                        history = _portable(history)
                    result = await agent.run(
                        _user_prompt(request),
                        deps=deps,
                        message_history=history,
                        model_settings=_run_settings(request, m.settings),
                        usage_limits=limits,
                        event_stream_handler=observe if _streams(request) else None,
                        capabilities=[ResponseObserver(request.on_response)] if request.on_response else None,
                    )
                    # The agent's output spec follows `request.output_type` (OutT), which the checker cannot tie to it.
                    output = cast(OutT, result.output)
                    messages = result.all_messages()
        finally:
            _RUN_TOOLS.reset(tools)
            self._spills.clear()
            # The meter records usage on exit, including failed requests.
            if meter is not None:
                capture.usage = meter.usage
            seen = messages or list(captured)
            capture.requests = meter.requests if meter else 0
            capture.trace_json = _trace_messages(self._loop.config, seen)
        if output is None:  # pragma: no cover - failure is raised above
            raise RuntimeError(f"loop {self._loop.name} finished without output")
        commit: Commit | None = None
        if store is not None and conversation is not None and not request.ephemeral:
            window = ConversationWindow(
                model_id=m.spec.id,
                messages_json=ModelMessagesTypeAdapter.dump_json(_durable(messages, request)).decode(),
            )
            notify = None
            if compaction is not None and request.harness.compact:
                settings = CompactionSettings(
                    deps.role,
                    request.name,
                    request.ctx,
                    request.harness,
                    m.spec.context_window,
                    refresh_key=request.refresh_on_compaction[0] if request.refresh_on_compaction else None,
                )
                notify = partial(compaction.after_turn, settings, revision)

            async def persist() -> None:
                await store.save(conversation.key, window, previous=previous, after_commit=notify)

            commit = persist
        return LoopResult(
            output=output,
            requests=capture.requests,
            usage=capture.usage,
            commit=commit,
        )

    def cancel(self) -> None:
        if self._compaction is not None:
            self._compaction.cancel()

    def close(self) -> None:
        self._closed = True
        self.cancel()
        self._agent = self._built = self._model = None
        self._spills.clear()

    def _agent_for(
        self, request: LoopRequest[Any], m: Metering, schema: type[BaseModel] | None
    ) -> Agent[TurnDeps, Any]:
        """The agent for this run: the one held, unless the run needs another configuration or model."""
        has_tools = bool(request.tools)
        built = _Build(
            name=request.name,
            instructions=request.instructions,
            schema=schema,
            harness=request.harness,
            has_tools=has_tools,
            spec=m.spec,
        )
        if self._agent is not None and built == self._built and m.model is self._model:
            return self._agent
        capabilities = build_capabilities(
            request.harness,
            has_tools=has_tools,
            spill_store=self._spills if has_tools and request.harness.spill else None,
        )
        agent: Agent[TurnDeps, Any] = Agent(
            m.model,
            # Empty text endings must reach the completion check instead of spending a no_output retry first.
            # Structured output keeps its schema; the checker cannot tie it to `request.output_type`.
            output_type=cast(Any, m.output_spec(schema) if schema is not None else str | None),
            instructions=request.instructions,
            deps_type=TurnDeps,
            toolsets=[DynamicToolset(_run_tools, per_run_step=False)],
            capabilities=[m.capability, *capabilities],
            retries={"tools": 1, "output": 1},
            end_strategy="exhaustive",
            name=request.name,
        )
        agent.output_validator(_check_completion)
        self._agent, self._built, self._model = agent, built, m.model
        logger.debug("agent %s built for %s on %s", request.name, request.purpose, m.spec.id)
        return agent


class PydanticAiLoop:
    "Run a metered tool loop through the model gateway."

    name = "pydantic_ai"
    tool_names = PrefixedToolNames()

    def __init__(
        self,
        gateway: Gateway,
        *,
        config: AgentsConfig | None = None,
        windows: WindowStore | None = None,
        record: Callable[[AgentTrace], Awaitable[None]] | None = None,
    ) -> None:
        self.gateway = gateway
        self.config = config or AgentsConfig()
        self.windows = windows
        self.record = record

    async def run[OutT: BaseModel | str](self, request: LoopRequest[OutT], capture: LoopCapture) -> LoopResult[OutT]:
        """Run once on a fresh agent, built as a long-lived agent builds its own."""
        return await self.agent().run(request, capture)

    def agent(self, conversation: Conversation | None = None) -> LoopAgent:
        return PydanticAiAgent(self, conversation)


def _trace_messages(config: AgentsConfig, messages: list[ModelMessage]) -> str | None:
    """The run's messages as its trace keeps them, if the configuration keeps any."""
    if not config.keep_messages or not messages:
        return None
    try:
        kept = messages if config.keep_thinking else _strip_thinking(messages)
        return ModelMessagesTypeAdapter.dump_json(kept).decode("utf-8")
    except Exception:  # noqa: BLE001 - trace serialization is best effort
        logger.warning("could not serialize agent messages for trace", exc_info=True)
        return None


def _streams(request: LoopRequest[Any]) -> bool:
    """Whether the run streams: only an observer of its output needs the stream."""
    return request.on_output is not None or request.on_text is not None


async def _stream_output(request: LoopRequest[Any], events: AsyncIterable[AgentStreamEvent], stream: int) -> None:
    """Forward one event stream of the run; each text part it starts is keyed by this stream and its own number."""
    on_text = request.on_text
    await forward_output(
        events,
        request.on_output,
        on_text=(lambda part, text: on_text(TextPartKey(stream, part), text)) if on_text is not None else None,
        check=request.deps.check_cancel,
    )


__all__ = [
    "PydanticAiAgent",
    "PydanticAiLoop",
    "ResponseObserver",
    "TurnSpillStore",
    "bind_tools",
    "build_capabilities",
]
