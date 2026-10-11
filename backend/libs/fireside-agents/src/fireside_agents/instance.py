"""实例运行时（20-agents.md §3）：档案 + 现场组装的 pydantic-ai ``Agent``，一次调用 = 一次 ``run``。

- 实例对象一次性：由 ``AgentHost`` 按档案构造，调用完丢弃；跨回合的"经历"只在事件日志里（INV-2）。
- 计量走 ``Gateway.metered``：一次调用 = 账本一条（工具循环里的多次请求合在一起）；内心独白是另一条。
- 请求侧不开启 thinking；模型仍返回的思考片段按 ``agents.keep_thinking``（缺省开）保留在 trace 的消息里，
  但绝不进入事件或上下文（AC-AGT-05：独白不靠 thinking，thinking 不进事件）。
- 每次调用都写一条 ``AgentTrace``（成败都写；写失败只记日志）。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Generic, TypeVar

from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.ids import new_agent_trace_id
from fireside_llm import CallContext, Gateway, Usage
from pydantic import BaseModel
from pydantic_ai import Agent, capture_run_messages
from pydantic_ai.messages import ModelMessage, ModelMessagesTypeAdapter, ModelResponse, ThinkingPart
from pydantic_ai.usage import UsageLimits

from fireside_agents.config import AgentsConfig
from fireside_agents.harness import build_capabilities
from fireside_agents.model import AgentProfile, AgentTemplate, AgentTrace, EffectiveAgent, default_template
from fireside_agents.ports import TraceSink
from fireside_agents.tools import TurnDeps, build_tools

logger = logging.getLogger(__name__)

OutT = TypeVar("OutT", bound=BaseModel)


@dataclass(frozen=True)
class InstanceResult(Generic[OutT]):
    output: OutT
    trace: AgentTrace
    inner_monologues: tuple[str, ...] = ()


def _strip_thinking(messages: list[ModelMessage]) -> list[ModelMessage]:
    """thinking 关闭保存时，把 ThinkingPart 从将要入库的消息里剔除（事件路径永不接触 thinking）。"""

    out: list[ModelMessage] = []
    for m in messages:
        if isinstance(m, ModelResponse) and any(isinstance(p, ThinkingPart) for p in m.parts):
            from dataclasses import replace

            m = replace(m, parts=[p for p in m.parts if not isinstance(p, ThinkingPart)])
        out.append(m)
    return out


class AgentInstance:
    """所有角色实例的基类。子类给出 ``purpose``、基础指令与输出类型，并组织提示词。"""

    purpose: str = ""

    def __init__(
        self,
        profile: AgentProfile,
        *,
        gateway: Gateway,
        template: AgentTemplate | None = None,
        skill_roots: Sequence[Path] = (),
        traces: TraceSink | None = None,
        config: AgentsConfig | None = None,
    ) -> None:
        self.profile = profile
        self.agent = EffectiveAgent(template or default_template(profile.role), profile)
        self.skill_roots = tuple(skill_roots)
        self.gateway = gateway
        self.traces = traces
        self.config = config or AgentsConfig()

    # ------------------------------------------------------------ 指令
    def instructions(self, base: str) -> str:
        """最终系统提示词：角色基础指令 → 模板的系统提示词 → 档案（世界观 / 口吻 / 额外要求）。"""
        return self.agent.system_prompt(base)

    def call_context(self, ctx: CallContext) -> CallContext:
        """这次调用的模型由 Agent 的有效配置决定（命门幕先看命门幕模型）；没配 → 交给 llm 的缺省槽位。"""
        model = self.agent.model_for(key_act=ctx.is_key_act)
        return replace(ctx, model_override=model) if model else ctx

    # ------------------------------------------------------------ 运行
    async def run(
        self, *, prompt: str, base_instructions: str, output_type: type[OutT], deps: TurnDeps
    ) -> InstanceResult[OutT]:
        ctx: CallContext = self.call_context(deps.ctx)
        started = self._now()
        output: OutT | None = None
        messages: list[ModelMessage] = []
        outcome = "failed"
        error: str | None = None
        usage: Usage | None = None
        meter = None
        captured: list[ModelMessage] = []
        try:
            with capture_run_messages() as captured:
                async with self.gateway.metered(self.purpose, ctx, output_model=output_type) as m:
                    meter = m
                    names = self.agent.tools if m.supports_tools else ()
                    capabilities = build_capabilities(
                        self.agent.harness,
                        role=self.profile.role,
                        skill_roots=self.skill_roots,
                        context_window=m.spec.context_window,
                        supports_tools=m.supports_tools,
                    )
                    agent: Agent[TurnDeps, OutT] = Agent(
                        m.model,
                        output_type=m.output_spec(output_type),
                        instructions=self.instructions(base_instructions),
                        deps_type=TurnDeps,
                        tools=build_tools(names),
                        capabilities=capabilities,
                        retries={"tools": 1, "output": 1},
                        end_strategy="early",
                        name=f"{self.profile.role}.{self.profile.seat_id or self.profile.channel_id}",
                    )
                    limits = UsageLimits(request_limit=self.profile.max_tool_calls + 3)
                    result = await agent.run(prompt, deps=deps, model_settings=m.settings, usage_limits=limits)
                    output = result.output
                    messages = result.all_messages()
            outcome = "ok"
        except DomainError as exc:
            outcome = "cancelled" if exc.code in (ErrorCode.E_CANCELLED, ErrorCode.E_INTERRUPTED) else "failed"
            error = f"{exc.code.value}: {exc.message}"
            messages = list(captured) if not messages else messages
            raise
        except BaseException as exc:
            cancelled = not isinstance(exc, Exception) or type(exc).__name__ == "RunCancelledError"
            outcome = "cancelled" if cancelled else "failed"
            error = f"{type(exc).__name__}: {exc}"
            messages = list(captured) if not messages else messages
            raise
        finally:
            # metered 的退出过程在成败两条路径都会结算；此处已退出上下文，不能只在成功时读取用量。
            if meter is not None:
                usage = meter.usage
            trace = self._trace(
                deps, started=started, outcome=outcome, output=output, messages=messages, usage=usage, error=error
            )
            await self._record(trace)
        if output is None:  # pragma: no cover - 成功路径必有输出；失败路径上面已经抛出
            raise RuntimeError(f"agent {self.profile.role} finished without output")
        return InstanceResult(output=output, trace=trace, inner_monologues=tuple(deps.inner_monologues))

    # ------------------------------------------------------------ trace
    def _now(self) -> datetime:
        return self.gateway.clock.now()

    def _trace(
        self,
        deps: TurnDeps,
        *,
        started: datetime,
        outcome: str,
        output: BaseModel | None,
        messages: list[ModelMessage],
        usage: Usage | None,
        error: str | None,
    ) -> AgentTrace:
        ctx = deps.ctx
        messages_json = None
        if self.config.keep_messages and messages:
            try:
                kept = messages if self.config.keep_thinking else _strip_thinking(messages)
                messages_json = ModelMessagesTypeAdapter.dump_json(kept).decode("utf-8")
            except Exception:  # noqa: BLE001 - 序列化失败不影响调用
                logger.warning("could not serialize agent messages for trace", exc_info=True)
        p = self.profile
        return AgentTrace(
            id=new_agent_trace_id(),
            role=p.role,
            purpose=self.purpose,
            outcome=outcome,  # type: ignore[arg-type]
            started_at=started,
            ended_at=self._now(),
            profile_id=p.id if p.persisted else None,
            profile_version=p.version if p.persisted else None,
            channel_id=ctx.channel_id or p.channel_id,
            seat_id=p.seat_id or ctx.seat_id,
            run_id=ctx.run_id,
            act_id=ctx.act_id,
            dry_run=bool(getattr(deps, "dry_run", False)),
            tool_calls=tuple(deps.tool_calls),
            inner_monologues=tuple(deps.inner_monologues),
            output=output.model_dump(mode="json") if output is not None else None,
            messages_json=messages_json,
            context_json=deps.context.to_json() if deps.context is not None else None,
            requests=sum(1 for msg in messages if isinstance(msg, ModelResponse)),
            tokens_in=usage.tokens_in if usage else 0,
            tokens_out=usage.tokens_out if usage else 0,
            cost_usd_micros=usage.cost_usd_micros if usage else 0,
            error=error,
        )

    async def _record(self, trace: AgentTrace) -> None:
        logger.info(
            "agent %s %s outcome=%s tools=%s monologues=%d tokens=%d/%d run=%s",
            trace.role,
            trace.seat_id or trace.channel_id,
            trace.outcome,
            [c.name for c in trace.tool_calls],
            len(trace.inner_monologues),
            trace.tokens_in,
            trace.tokens_out,
            trace.run_id,
        )
        if self.traces is None:
            return
        try:
            await self.traces.record(trace)
        except Exception:  # noqa: BLE001 - 记录失败绝不影响推演
            logger.warning("could not record agent trace %s", trace.id, exc_info=True)


__all__ = ["AgentInstance", "InstanceResult"]
