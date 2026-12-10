"Execute one agent turn and record its outcome."

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Generic, TypeVar

from fireside_kernel.errors import DomainError, ErrorCode
from pydantic import BaseModel

from fireside.agents.config import AgentsConfig
from fireside.agents.defaults import default_template
from fireside.agents.loop import (
    AgentLoop,
    CompactionRequest,
    LoopAgent,
    LoopCapture,
    LoopRequest,
    LoopResult,
    LoopTool,
    TextPartKey,
    ToolChoice,
)
from fireside.agents.sources import TraceSink
from fireside.agents.tools import ToolOutputBudget, TurnDeps
from fireside.llm.gateway import Gateway
from fireside.models.agents import AgentRole, AgentTemplate, AgentTrace, TraceOutcome
from fireside.models.ids import new_agent_trace_id
from fireside.models.llm import CallContext, Message, Usage

logger = logging.getLogger(__name__)

OutT = TypeVar("OutT", bound=BaseModel | str)


@dataclass(frozen=True)
class InstanceResult(Generic[OutT]):
    output: OutT
    trace: AgentTrace
    session_json: str | None = None


@dataclass(frozen=True)
class CompactionRun:
    """Result of a background compaction call awaiting splice and trace recording."""

    messages_json: str
    trace: AgentTrace


class AgentInstance:
    def __init__(
        self,
        role: AgentRole,
        *,
        purpose: str,
        gateway: Gateway,
        loop: AgentLoop,
        template: AgentTemplate | None = None,
        traces: TraceSink | None = None,
        config: AgentsConfig | None = None,
    ) -> None:
        self.role: AgentRole = role
        self.purpose = purpose
        self.template = template or default_template(role)
        self.gateway = gateway
        self.loop = loop
        self.traces = traces
        self.config = config or AgentsConfig()

    def _now(self) -> datetime:
        return self.gateway.clock.now()

    async def run(
        self,
        *,
        prompt: str,
        instructions: str,
        output_type: type[OutT],
        ctx: CallContext,
        tools: Sequence[LoopTool] = (),
        max_tool_calls: int = 4,
        on_output: Callable[[str], None] | None = None,
        on_text: Callable[[TextPartKey, str], None] | None = None,
        on_response: Callable[[tuple[str, ...]], None] | None = None,
        on_tool_status: Callable[[str], None] | None = None,
        max_tokens: int | None = None,
        history_json: str | None = None,
        history: tuple[Message, ...] = (),
        output_budget: ToolOutputBudget | None = None,
        trace_context: dict[str, str | int] | None = None,
        previous_model: str | None = None,
        private_records: Callable[[], Awaitable[str]] | None = None,
        completion_check: Callable[[], Awaitable[str | None]] | None = None,
        tool_choice: ToolChoice = "auto",
        compaction_focus: str = "",
        append_template_prompt: bool = True,
        ephemeral_prompt: str = "",
        agent: LoopAgent | None = None,
    ) -> InstanceResult[OutT]:
        """Run the agent and record the trace, including failures.

        With `tool_choice="none"` the tools stay advertised but the model is asked for text only. Should the history
        overflow the context window during the run, its summary keeps what `compaction_focus` names; empty leaves the
        loop's generic default. The role template's system prompt follows the instructions unless
        `append_template_prompt` is false: then the instructions are sent as given, because the caller placed that
        prompt in them itself or left it out. An ephemeral prompt follows the prompt behind a cache boundary in this
        run's requests: the trace records it as sent, and the returned session leaves it out. `on_text` follows each
        streamed text part under its own key, and `on_response` receives the text parts of every model response the
        run completes, before the run acts on it. The run goes to `agent`, a long-lived agent of the conversation, when
        one is given, and otherwise to a fresh agent of the loop.
        """
        started = self._now()
        capture = LoopCapture()
        call_ctx = (
            ctx.model_copy(update={"model_override": self.template.model})
            if self.template.model and not ctx.model_override
            else ctx
        )
        deps = TurnDeps(
            role=self.role,
            ctx=ctx,
            config=self.config,
            max_tool_calls=max_tool_calls,
            output_budget=output_budget,
            private_records=private_records,
            completion_check=completion_check,
            compaction_focus=compaction_focus,
        )
        request = LoopRequest(
            purpose=self.purpose,
            name=f"{self.role}.{ctx.seat_id or ctx.game_id or ctx.world_id or ''}",
            prompt=prompt,
            instructions=self.template.instructions(instructions) if append_template_prompt else instructions,
            output_type=output_type,
            tools=tuple(tools),
            harness=self.template.harness,
            ctx=call_ctx,
            deps=deps,
            max_tool_calls=max_tool_calls,
            max_tokens=max_tokens,
            history_json=history_json,
            history=history,
            previous_model=previous_model,
            on_output=on_output,
            on_text=on_text,
            on_response=on_response,
            on_tool_status=on_tool_status,
            tool_choice=tool_choice,
            ephemeral_prompt=ephemeral_prompt,
        )
        result: LoopResult[OutT] | None = None
        output: OutT | None = None
        outcome: TraceOutcome = "failed"
        error: str | None = None
        try:
            result = await (agent if agent is not None else self.loop).run(request, capture)
            output = result.output
            outcome = "ok"
        except DomainError as exc:
            outcome = "cancelled" if exc.code in (ErrorCode.E_CANCELLED, ErrorCode.E_INTERRUPTED) else "failed"
            error = f"{exc.code.value}: {exc.message}"
            raise
        except BaseException as exc:
            outcome = "cancelled" if not isinstance(exc, Exception) else "failed"
            error = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            observed = result if result is not None else capture  # Partial observations survive a failed call.
            trace = self._trace(
                deps,
                started=started,
                outcome=outcome,
                output=output,
                requests=observed.requests,
                usage=observed.usage,
                messages_json=observed.messages_json,
                error=error,
            )
            if trace_context is not None:
                trace = trace.model_copy(update={"output": {**(trace.output or {}), "_context": trace_context}})
            await self._record(trace)
        if output is None:  # pragma: no cover - failure is raised above
            raise RuntimeError(f"agent {self.role} finished without output")
        return InstanceResult(output=output, trace=trace, session_json=result.session_json if result else None)

    def compaction_due(self, session_json: str | None, *, context_window: int) -> bool:
        """Whether a stored session crossed the fraction or the absolute trigger, whichever comes first."""
        harness = self.template.harness
        if not harness.compact or not session_json:
            return False
        return self.loop.session_tokens(session_json) >= harness.compact_threshold(context_window)

    async def compact(
        self,
        *,
        session_json: str,
        ctx: CallContext,
        private_records: Callable[[], Awaitable[str]] | None = None,
        compaction_focus: str = "",
        agent: LoopAgent | None = None,
    ) -> CompactionRun:
        """Summarize a stored session in the background; caller records the trace once applied or discarded.

        The summary keeps what `compaction_focus` names, or the loop's generic default when it is empty, and the
        private records follow it verbatim. It runs on `agent`, the conversation's long-lived agent, when one is given.
        """
        started = self._now()
        capture = LoopCapture()
        call_ctx = (
            ctx.model_copy(update={"model_override": self.template.model})
            if self.template.model and not ctx.model_override
            else ctx
        )
        deps = TurnDeps(
            role=self.role,
            ctx=ctx,
            config=self.config,
            max_tool_calls=0,
            private_records=private_records,
            compaction_focus=compaction_focus,
        )
        request = CompactionRequest(
            purpose=self.purpose,
            name=f"{self.role}.{ctx.seat_id or ctx.game_id or ''}.compaction",
            harness=self.template.harness,
            ctx=call_ctx,
            deps=deps,
            session_json=session_json,
        )
        outcome: TraceOutcome = "failed"
        error: str | None = None
        try:
            compacted = await (agent if agent is not None else self.loop).compact(request, capture)
            outcome = "ok"
        except DomainError as exc:
            outcome = "cancelled" if exc.code in (ErrorCode.E_CANCELLED, ErrorCode.E_INTERRUPTED) else "failed"
            error = f"{exc.code.value}: {exc.message}"
            trace = self._trace(
                deps,
                started=started,
                outcome=outcome,
                output=None,
                requests=capture.requests,
                usage=capture.usage,
                messages_json=None,
                error=error,
            )
            await self._record(trace.model_copy(update={"output": {"compaction": False}}))
            raise
        except BaseException as exc:
            outcome = "cancelled" if not isinstance(exc, Exception) else "failed"
            error = f"{type(exc).__name__}: {exc}"
            trace = self._trace(
                deps,
                started=started,
                outcome=outcome,
                output=None,
                requests=capture.requests,
                usage=capture.usage,
                messages_json=None,
                error=error,
            )
            await self._record(trace.model_copy(update={"output": {"compaction": False}}))
            raise
        trace = self._trace(
            deps,
            started=started,
            outcome=outcome,
            output=None,
            requests=capture.requests,
            usage=capture.usage,
            messages_json=None,
            error=None,
        )
        return CompactionRun(messages_json=compacted, trace=trace)

    async def record_compaction(self, run: CompactionRun, *, applied: bool) -> None:
        """Record the compaction trace truthfully based on whether the summary was spliced in or discarded."""
        trace = run.trace.model_copy(update={"output": {"compaction": applied}})
        if not applied:
            logger.info(
                "agent %s %s compaction discarded tokens=%d/%d",
                trace.role,
                trace.seat_id or trace.game_id,
                trace.tokens_in,
                trace.tokens_out,
            )
        await self._record(trace)

    def _trace(
        self,
        deps: TurnDeps,
        *,
        started: datetime,
        outcome: TraceOutcome,
        output: BaseModel | str | None,
        requests: int,
        usage: Usage | None,
        messages_json: str | None,
        error: str | None,
    ) -> AgentTrace:
        ctx = deps.ctx
        return AgentTrace(
            id=new_agent_trace_id(),
            role=self.role,
            purpose=self.purpose,
            outcome=outcome,
            started_at=started,
            ended_at=self._now(),
            game_id=ctx.game_id,
            seat_id=ctx.seat_id,
            tool_calls=tuple(deps.tool_calls),
            output=output.model_dump(mode="json")
            if isinstance(output, BaseModel)
            else {"text": output}
            if output is not None
            else None,
            messages_json=messages_json,
            requests=requests,
            tokens_in=usage.tokens_in if usage else 0,
            tokens_out=usage.tokens_out if usage else 0,
            cost_usd_micros=usage.cost_usd_micros if usage else 0,
            error=error,
            loop=self.loop.name,
            requested_model=ctx.model_override or self.template.model,
            model=(usage.model or None) if usage else None,
            cost_unknown=usage.cost_unknown if usage else False,
        )

    async def _record(self, trace: AgentTrace) -> None:
        logger.info(
            "agent %s %s outcome=%s tools=%s tokens=%d/%d",
            trace.role,
            trace.seat_id or trace.game_id,
            trace.outcome,
            [c.name for c in trace.tool_calls],
            trace.tokens_in,
            trace.tokens_out,
        )
        if self.traces is None:
            return
        try:
            await self.traces.record(trace)
        except Exception:  # noqa: BLE001 - a logging failure must not interrupt play
            logger.warning("could not record agent trace %s", trace.id, exc_info=True)


__all__ = ["AgentInstance", "CompactionRun", "InstanceResult"]
