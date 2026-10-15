"""loop 契约（harness 是第二公民，20-agents.md §3.2）：中立工具目录、pydantic-ai 绑定、可替换性。

``ScriptedLoop`` 是一个完全不经 pydantic-ai 的假 harness：证明实例层只依赖 ``AgentLoop`` 契约，
成功路径拿 ``LoopResult``，失败路径读 ``LoopCapture`` 的部分观察。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import pytest
from pydantic import BaseModel

from fireside_agents import AgentHost, AgentsConfig, LoopCapture, LoopRequest, LoopResult
from fireside_agents.contracts import SeatInfo, TurnHints
from fireside_agents.loop import PrefixedToolNames
from fireside_agents.loops import build_loop
from fireside_agents.model import TOOL_PERSPECTIVE, default_profile, default_template
from fireside_agents.outputs import InstructionOut, TurnOutput
from fireside_agents.loops.pydantic_ai import PydanticAiLoop, bind_tools
from fireside_agents.tool_host import ToolHost
from fireside_agents.tools import TOOL_LIBRARY, TurnDeps, build_loop_tools
from fireside_kernel.clock import FrozenClock
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_llm import CallContext, Usage
from pydantic import ValidationError as PydanticValidationError

# ---------------------------------------------------------------- 中立工具目录


def _host(*tools, deps: TurnDeps | None = None) -> ToolHost:
    if deps is None:
        deps = TurnDeps(
            profile=default_profile("chn_1", "actor", "seat_1"),
            ctx=CallContext(channel_id="chn_1", seat_id="seat_1"),
            config=AgentsConfig(),
        )
    return ToolHost(tools, deps)


def test_tool_library_derives_schema_and_description():
    recall = TOOL_LIBRARY["recall"]
    assert recall.name == "recall"
    assert recall.description == TOOL_LIBRARY["recall"].func.__doc__.strip()
    assert dict(recall.parameters) == {
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
        "additionalProperties": False,
    }
    assert dict(TOOL_LIBRARY["look_around"].parameters) == {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    }
    assert set(TOOL_LIBRARY) == set(TOOL_PERSPECTIVE)
    assert all(t.description for t in TOOL_LIBRARY.values())


def test_build_loop_tools_keeps_known_order_and_drops_unknown():
    tools = build_loop_tools(("recall", "look_around", "nope"))
    assert [t.name for t in tools] == ["recall", "look_around"]


# ---------------------------------------------------------------- pydantic-ai 绑定


def test_bind_tools_preserves_schema_and_description():
    tool = TOOL_LIBRARY["recall"]
    host = _host(tool)
    [bound] = bind_tools(host)
    assert host.listed.is_set()  # 直连传输：绑定即已交付目录（就绪）
    fs = bound.function_schema
    assert bound.name == "recall"
    assert bound.description == tool.description  # 给模型的描述以中立目录为准
    assert dict(fs.json_schema) == dict(tool.parameters)


# ---------------------------------------------------------------- 可替换性（中立的假 harness）


class ScriptedLoop:
    """假 harness：记录收到的请求，按脚本出结果或抛错；不经 pydantic-ai。"""

    name = "scripted"
    tool_names = PrefixedToolNames()

    def __init__(self, behave: Callable[[LoopRequest[BaseModel], LoopCapture], Awaitable[LoopResult[BaseModel]]]):
        self.behave = behave
        self.seen: list[LoopRequest[BaseModel]] = []

    async def run[OutT: BaseModel](self, request: LoopRequest[OutT], capture: LoopCapture) -> LoopResult[OutT]:
        self.seen.append(request)  # type: ignore[arg-type]  测试记录用，泛型收宽
        return await self.behave(request, capture)  # type: ignore[arg-type,return-value]  脚本按输出类型构造


class _Traces:
    def __init__(self):
        self.recorded = []

    async def record(self, trace):
        self.recorded.append(trace)


class _Gw:
    """只提供时钟的网关桩：中立的假 harness 不需要模型网关。"""

    clock = FrozenClock()


def _usage() -> Usage:
    return Usage(tokens_in=120, tokens_out=30, cost_usd_micros=45, model="scripted:m")


async def test_instance_runs_against_neutral_loop():
    """换掉 harness 不动实例层：请求字段齐全，trace 用 LoopResult 的观察值。"""
    out = InstructionOut(instruction="先到门边，别急着开口。")
    traces = _Traces()

    async def behave(request, capture):
        return LoopResult(output=out, requests=2, usage=_usage(), messages_json='{"transcript":"…"}')

    loop = ScriptedLoop(behave)
    host = AgentHost(_Gw(), traces=traces, loop=loop)
    director = await host.director("chn_1")
    ctx = CallContext(channel_id="chn_1", act_id="act_1")
    deps = host.deps(director, ctx)
    seat = SeatInfo(seat_id="seat_1", entity_id="ent_1", name="张三")

    text = await director.instruct("本幕方向", "无", "【本幕】摘要", seat, deps)

    assert text == "先到门边，别急着开口。"
    req = loop.seen[0]
    assert req.purpose == "director_instruct"
    assert req.name.startswith("director.")
    assert "你是导演" in req.instructions and "本幕方向" in req.prompt
    assert req.output_type is InstructionOut
    assert [t.name for t in req.tools] == ["seat_profile", "search_facts"]  # 导演缺省工具
    assert req.max_tool_calls == director.profile.max_tool_calls
    assert req.deps is deps and req.ctx.channel_id == "chn_1"
    [trace] = traces.recorded
    assert trace.outcome == "ok" and trace.purpose == "director_instruct"
    assert (trace.requests, trace.tokens_in, trace.tokens_out, trace.cost_usd_micros) == (2, 120, 30, 45)
    assert trace.messages_json == '{"transcript":"…"}'
    assert trace.output == out.model_dump(mode="json")


async def test_actor_prompt_names_tools_as_the_engine_shows_them():
    """提示词里提到的工具名经 ``loop.tool_names.visible`` 渲染（22-tool-layer §3.4 第 4 条），不写死规范名。"""
    out = TurnOutput(speech="嗯。")

    async def behave(request, capture):
        return LoopResult(output=out, requests=1, usage=None, messages_json=None)

    loop = ScriptedLoop(behave)
    loop.tool_names = PrefixedToolNames("mcp__fireside__")
    host = AgentHost(_Gw(), loop=loop)
    actor = await host.actor("chn_1", "seat_1")
    seat = SeatInfo(seat_id="seat_1", entity_id="ent_1", name="张三")
    await actor.take_turn("【本幕】门边。", seat, TurnHints(), CallContext(channel_id="chn_1", seat_id="seat_1"))
    text = loop.seen[0].instructions
    assert "先用 mcp__fireside__inner_monologue 在心里想一想" in text  # 缺省「按需」独白
    for name in ("recall", "what_i_know_about", "look_around"):
        assert f"用 mcp__fireside__{name}" in text
    assert [t.name for t in loop.seen[0].tools] == ["inner_monologue", "recall", "what_i_know_about", "look_around"]


async def test_actor_prompt_only_names_tools_in_this_turns_catalog():
    """档案去掉了几件工具：提示词不再提它们（提到目录外的工具会诱使模型调用，外部引擎上越界即中断）。"""
    from dataclasses import replace

    from fireside_agents.model import MonologuePolicy

    out = TurnOutput(speech="嗯。")

    async def behave(request, capture):
        return LoopResult(output=out, requests=1, usage=None, messages_json=None)

    class _Profiles:
        async def get(self, channel_id, role, seat_id=None):
            base = default_profile(channel_id, role, seat_id)
            return replace(base, tools=("recall",), monologue=MonologuePolicy(mode="off"))

    loop = ScriptedLoop(behave)
    loop.tool_names = PrefixedToolNames("mcp__fireside__")
    actor = await AgentHost(_Gw(), profiles=_Profiles(), loop=loop).actor("chn_1", "seat_1")
    seat = SeatInfo(seat_id="seat_1", entity_id="ent_1", name="张三")
    await actor.take_turn("【本幕】门边。", seat, TurnHints(), CallContext(channel_id="chn_1", seat_id="seat_1"))
    text = loop.seen[0].instructions
    assert [t.name for t in loop.seen[0].tools] == ["recall"]
    assert "需要时可以用 mcp__fireside__recall 回想。" in text
    for absent in ("inner_monologue", "what_i_know_about", "look_around"):
        assert absent not in text


async def test_neutral_loop_failure_keeps_partial_observation():
    """失败原样上抛，trace 读 capture 里 harness 留下的部分观察。"""
    traces = _Traces()
    primary = RuntimeError("synthetic harness failure")

    async def behave(request, capture):
        capture.requests = 1
        capture.usage = _usage()
        capture.messages_json = '{"partial": true}'
        raise primary

    loop = ScriptedLoop(behave)
    host = AgentHost(_Gw(), traces=traces, loop=loop)
    director = await host.director("chn_1")
    deps = host.deps(director, CallContext(channel_id="chn_1"))
    seat = SeatInfo(seat_id="seat_1", entity_id="ent_1", name="张三")

    with pytest.raises(RuntimeError) as exc:
        await director.instruct("方向", "", "摘要", seat, deps)
    assert exc.value is primary  # harness 的收尾不得覆盖原始异常

    [trace] = traces.recorded
    assert trace.outcome == "failed" and trace.output is None
    assert (trace.requests, trace.tokens_in) == (1, 120)
    assert trace.messages_json == '{"partial": true}'
    assert trace.error == "RuntimeError: synthetic harness failure"


async def test_neutral_loop_cancellation_marks_trace_cancelled():
    traces = _Traces()

    async def behave(request, capture):
        capture.requests = 0
        raise DomainError(ErrorCode.E_CANCELLED, "用户取消")

    host = AgentHost(_Gw(), traces=traces, loop=ScriptedLoop(behave))
    director = await host.director("chn_1")
    deps = host.deps(director, CallContext(channel_id="chn_1"))
    seat = SeatInfo(seat_id="seat_1", entity_id="ent_1", name="张三")
    with pytest.raises(DomainError):
        await director.instruct("方向", "", "摘要", seat, deps)
    [trace] = traces.recorded
    assert trace.outcome == "cancelled"
    assert trace.error and trace.error.startswith("E_CANCELLED")


# ---------------------------------------------------------------- 注册表与配置


def test_build_loop_registry(monkeypatch):
    import fireside_agents.loops as loops_mod
    from fireside_agents.loops.claude_sdk import ClaudeSdkLoop
    from fireside_agents.loops.codex import CodexLoop

    with pytest.raises(DomainError) as exc:
        build_loop("claude_code", gateway=None)
    assert exc.value.details["loop"] == "claude_code"

    assert isinstance(build_loop("pydantic_ai", gateway=None, skill_roots=()), PydanticAiLoop)
    assert isinstance(build_loop("claude_sdk", gateway=None), ClaudeSdkLoop)
    assert isinstance(build_loop("codex", gateway=None), CodexLoop)

    from fireside_agents.loops.kimi_code import KimiCodeLoop
    from fireside_agents.loops.opencode import OpenCodeLoop

    monkeypatch.setattr(loops_mod, "find_cli", lambda name, fallbacks=(): f"/usr/bin/{name}")
    assert isinstance(build_loop("kimi_code", gateway=None), KimiCodeLoop)
    assert isinstance(build_loop("opencode", gateway=None), OpenCodeLoop)
    monkeypatch.setattr(loops_mod, "find_cli", lambda name, fallbacks=(): None)  # 本机没装命令行
    with pytest.raises(DomainError) as no_cli:
        build_loop("opencode", gateway=None)
    assert no_cli.value.details["command"] == "opencode" and "找不到本机的 opencode 命令行" in no_cli.value.message
    assert not loops_mod.loop_available("kimi_code") and loops_mod.loop_available("pydantic_ai")

    def missing(name: str, *args: object, **kwargs: object):  # 模拟可选依赖未安装
        return None if name == "claude_agent_sdk" else object()

    monkeypatch.setattr(loops_mod.importlib.util, "find_spec", missing)
    with pytest.raises(DomainError) as exc2:
        build_loop("claude_sdk", gateway=None)
    assert exc2.value.details["extra"] == "fireside-agents[claude]"
    assert not loops_mod.loop_available("claude_sdk") and loops_mod.loop_available("pydantic_ai")

    from fireside_agents import AgentsConfig

    assert AgentsConfig().loop == "pydantic_ai"
    with pytest.raises(PydanticValidationError):
        AgentsConfig(loop="claude_code")
    assert AgentHost(_Gw()).loop_for(default_template("actor")).name == "pydantic_ai"  # 模板没配 → 全局缺省


def test_template_loop_selects_harness_and_override_wins():
    from fireside_agents.model import AgentTemplate

    host = AgentHost(_Gw())
    assert host.loop_for(AgentTemplate(role="director", loop="claude_sdk")).name == "claude_sdk"
    assert host.loop_for(AgentTemplate(role="director", loop="codex")).name == "codex"
    scripted = ScriptedLoop(None)  # type: ignore[arg-type]  只验证选择，不会真跑
    assert AgentHost(_Gw(), loop=scripted).loop_for(AgentTemplate(role="director", loop="codex")) is scripted


def test_context_model_for_sdk_loops_needs_no_gateway_model():
    """SDK harness 不经网关：网关一个可用模型都没有时，上下文预算照样有窗口（真实运行发现开跑即失败）。"""
    from types import SimpleNamespace

    from fireside_agents.model import AgentProfile, AgentTemplate, EffectiveAgent
    from fireside_kernel.errors import ProviderError
    from fireside_llm import ModelSpec, Tier

    known_spec = ModelSpec(id="openai:gpt-4.1", provider="openai", tier=Tier.strong, context_window=1_000_000)

    class NoModelGw(_Gw):  # 目录在，但没有一个可用模型（无钥匙）
        catalog = SimpleNamespace(get=lambda model_id: known_spec if model_id == known_spec.id else None)

        def resolve_model(self, purpose, ctx):
            raise ProviderError(ErrorCode.E_PROVIDER_UNAVAILABLE, "没有可用的文字服务")

    gw = NoModelGw()
    ctx = CallContext(channel_id="chn_1")
    profile = default_profile("chn_1", "actor", "seat_1")

    def agent(**template: object) -> EffectiveAgent:
        return EffectiveAgent(AgentTemplate(role="actor", **template), profile)

    host = AgentHost(gw)
    with pytest.raises(ProviderError):  # 经网关的 harness：与实际调用同一解析
        host.context_model(agent(), "actor_turn", ctx, key_act=False)

    codex = host.context_model(agent(loop="codex"), "actor_turn", ctx, key_act=False)
    assert (codex.id, codex.context_window) == ("codex:default", 272_000)  # 运行时自选模型 → 登记窗口
    claude = AgentHost(gw, config=AgentsConfig(loop="claude_sdk")).context_model(
        agent(), "actor_turn", ctx, key_act=False
    )
    assert (claude.id, claude.context_window) == ("claude_sdk:default", 200_000)  # 全局缺省也算
    known = host.context_model(agent(loop="codex", model="openai:gpt-4.1"), "actor_turn", ctx, key_act=False)
    assert (known.id, known.context_window) == ("openai:gpt-4.1", 1_000_000)  # 目录认识的模型：用目录窗口
    keyed = EffectiveAgent(
        AgentTemplate(role="actor", loop="codex"), AgentProfile(**{**vars(profile), "key_act_model": "gpt-5.5"})
    )
    assert host.context_model(keyed, "actor_turn", ctx, key_act=True).id == "codex:gpt-5.5"
    kimi = host.context_model(agent(loop="kimi_code", model="kimi:kimi-code/k3"), "actor_turn", ctx, key_act=False)
    assert (kimi.id, kimi.context_window) == ("kimi_code:kimi:kimi-code/k3", 262_144)
    opencode = host.context_model(agent(loop="opencode"), "actor_turn", ctx, key_act=False)
    assert (opencode.id, opencode.context_window) == ("opencode:default", 128_000)
    scripted = ScriptedLoop(None)  # type: ignore[arg-type]  整体替换的 loop 不在注册表 → 经网关解析
    with pytest.raises(ProviderError):
        AgentHost(gw, loop=scripted).context_model(agent(loop="codex"), "actor_turn", ctx, key_act=False)


async def test_probe_loop_reports_install_gateway_and_dispatches(monkeypatch):
    """设置页的可用性：没装 → installed=False；内置看网关有无可用模型；SDK 实现转给各自的登录探测。"""
    from types import SimpleNamespace

    import fireside_agents.loops as loops_mod
    import fireside_agents.loops.claude_sdk as claude_mod
    import fireside_agents.loops.codex as codex_mod
    from fireside_agents.loops import LoopStatus, probe_loop
    from fireside_llm import ModelDefaults

    def router(forced: str | None, default: str) -> SimpleNamespace:
        return SimpleNamespace(
            policy=SimpleNamespace(force_model=forced),
            effective_defaults=lambda: ModelDefaults(default=default),
        )

    gw = SimpleNamespace(router=router(None, ""))
    builtin = await probe_loop("pydantic_ai", gw)  # type: ignore[arg-type]  只用到 router
    assert (builtin.installed, builtin.ready, builtin.auth) == (True, False, "gateway")
    gw.router = router(None, "anthropic:claude-sonnet-4-5")
    assert (await probe_loop("pydantic_ai", gw)).ready  # type: ignore[arg-type]
    gw.router = router("test:default", "")
    assert "test:default" in (await probe_loop("pydantic_ai", gw)).detail  # type: ignore[arg-type]

    async def fake_probe(gateway: object) -> LoopStatus:
        return LoopStatus(installed=True, ready=True, auth="login", detail="probe")

    monkeypatch.setattr(claude_mod, "probe_auth", fake_probe)
    monkeypatch.setattr(codex_mod, "probe_auth", fake_probe)
    assert (await probe_loop("claude_sdk", gw)).detail == "probe"  # type: ignore[arg-type]
    assert (await probe_loop("codex", gw)).detail == "probe"  # type: ignore[arg-type]

    monkeypatch.setattr(
        loops_mod,
        "missing_requirement",
        lambda name: None if name == "pydantic_ai" else "需要先安装可选依赖 fireside-agents[codex]",
    )
    missing = await probe_loop("codex", gw)  # type: ignore[arg-type]
    assert (missing.installed, missing.ready) == (False, False) and "fireside-agents[codex]" in missing.detail
    with pytest.raises(DomainError):
        await probe_loop("claude_code", gw)  # type: ignore[arg-type]
