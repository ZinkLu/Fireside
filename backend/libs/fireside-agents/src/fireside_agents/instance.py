"""实例运行时（20-agents.md §3）：档案 + 一个可替换的 agent loop，一次调用 = 一次 ``run``。

- 实例对象一次性：由 ``AgentHost`` 按档案构造，调用完丢弃；跨回合的"经历"只在事件日志里（INV-2）。
- 跑工具循环的是 ``loop.AgentLoop``（第二公民）：内置缺省为 pydantic-ai（``loops.pydantic_ai``），
  也可以换成 Claude Agent SDK / Codex 等实现；本文件只面对中立契约，不 import pydantic-ai。
- 计量归 harness：一次调用 = 账本一条（工具循环里的多次请求合在一起）；内心独白是另一条。
- 请求侧不开启 thinking；转录里思考片段的取舍由 harness 按 ``agents.keep_thinking`` 处理，
  但无论开关如何都不进事件或上下文（AC-AGT-05：独白不靠 thinking，thinking 不进事件）。
- 每次调用都写一条 ``AgentTrace``（成败都写；写失败只记日志）。
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Generic, TypeVar

from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.ids import new_agent_trace_id
from fireside_llm import CallContext, Gateway, Usage
from pydantic import BaseModel

from fireside_agents.config import AgentsConfig
from fireside_agents.loop import AgentLoop, LoopCapture, LoopRequest, LoopResult
from fireside_agents.model import AgentProfile, AgentTemplate, AgentTrace, EffectiveAgent, default_template
from fireside_agents.ports import TraceSink
from fireside_agents.tools import TurnDeps, build_loop_tools

logger = logging.getLogger(__name__)

OutT = TypeVar("OutT", bound=BaseModel)


@dataclass(frozen=True)
class InstanceResult(Generic[OutT]):
    output: OutT
    trace: AgentTrace
    inner_monologues: tuple[str, ...] = ()


class AgentInstance:
    """所有角色实例的基类。子类给出 ``purpose``、基础指令与输出类型，并组织提示词。"""

    purpose: str = ""

    def __init__(
        self,
        profile: AgentProfile,
        *,
        gateway: Gateway,
        loop: AgentLoop,
        template: AgentTemplate | None = None,
        traces: TraceSink | None = None,
        config: AgentsConfig | None = None,
    ) -> None:
        self.profile = profile
        self.agent = EffectiveAgent(template or default_template(profile.role), profile)
        self.gateway = gateway
        self.loop = loop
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
    def _request(
        self,
        prompt: str,
        base_instructions: str,
        output_type: type[OutT],
        deps: TurnDeps,
        on_output: Callable[[str], None] | None = None,
    ) -> LoopRequest[OutT]:
        return LoopRequest(
            purpose=self.purpose,
            name=f"{self.profile.role}.{self.profile.seat_id or self.profile.channel_id}",
            prompt=prompt,
            instructions=self.instructions(base_instructions),
            output_type=output_type,
            tools=build_loop_tools(self.agent.tools),
            harness=self.agent.harness,
            ctx=self.call_context(deps.ctx),
            deps=deps,
            max_tool_calls=self.profile.max_tool_calls,
            on_output=on_output,
        )

    async def run(
        self,
        *,
        prompt: str,
        base_instructions: str,
        output_type: type[OutT],
        deps: TurnDeps,
        on_output: Callable[[str], None] | None = None,
    ) -> InstanceResult[OutT]:
        """跑一次 loop 并写 trace。``on_output`` 收到当前模型响应的累计输出（只观察，见 ``LoopRequest``）。"""
        started = self._now()
        capture = LoopCapture()
        result: LoopResult[OutT] | None = None
        output: OutT | None = None
        outcome = "failed"
        error: str | None = None
        try:
            result = await self.loop.run(
                self._request(prompt, base_instructions, output_type, deps, on_output), capture
            )
            output = result.output
            outcome = "ok"
        except DomainError as exc:
            outcome = "cancelled" if exc.code in (ErrorCode.E_CANCELLED, ErrorCode.E_INTERRUPTED) else "failed"
            error = f"{exc.code.value}: {exc.message}"
            raise
        except BaseException as exc:
            cancelled = not isinstance(exc, Exception) or type(exc).__name__ == "RunCancelledError"
            outcome = "cancelled" if cancelled else "failed"
            error = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            observed = result if result is not None else capture  # 失败路径读 harness 留下的部分观察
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
        requests: int,
        usage: Usage | None,
        messages_json: str | None,
        error: str | None,
    ) -> AgentTrace:
        ctx = deps.ctx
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
            requests=requests,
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
