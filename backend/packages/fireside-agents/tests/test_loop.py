"""Contracts for interchangeable agent loops."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import pytest
from pydantic import BaseModel

from agent_fixtures import LOOK_AROUND, RECALL, InstructionOut, SpeechOut
from fireside_agents.host import AgentHost
from fireside_agents.config import AgentsConfig
from fireside_agents.loop import LoopCapture, LoopRequest, LoopResult
from fireside_agents.loop import PrefixedToolNames
from fireside_agents.loops import build_loop
from fireside_agents.loops.pydantic_ai import PydanticAiLoop, bind_tools
from fireside_agents.defaults import default_template
from fireside_agents.tool_host import ToolHost
from fireside_agents.tools import TurnDeps
from fireside_kernel.clock import FrozenClock
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_models.llm import CallContext, Usage
from pydantic import ValidationError as PydanticValidationError


def _host(*tools, deps: TurnDeps | None = None) -> ToolHost:
    if deps is None:
        deps = TurnDeps(
            role="npc",
            ctx=CallContext(game_id="gam_1", seat_id="seat_1"),
            config=AgentsConfig(),
        )
    return ToolHost(tools, deps)


def test_define_tool_derives_schema_and_description():
    assert RECALL.name == "recall"
    assert RECALL.description == RECALL.func.__doc__.strip()
    schema = dict(RECALL.parameters)
    assert schema["required"] == ["query"]
    assert set(schema["properties"]) == {"query", "limit"}
    assert schema["additionalProperties"] is False
    assert dict(LOOK_AROUND.parameters)["properties"] == {}


def test_bind_tools_preserves_schema_and_description():
    tool = RECALL
    host = _host(tool)
    [bound] = bind_tools(host)
    fs = bound.function_schema
    assert bound.name == "recall"
    assert bound.description == tool.description
    assert dict(fs.json_schema) == dict(tool.parameters)


class ScriptedLoop:
    """Record requests and replay a sequence of results or exceptions."""

    name = "scripted"
    tool_names = PrefixedToolNames()

    def __init__(self, behave: Callable[[LoopRequest[BaseModel], LoopCapture], Awaitable[LoopResult[BaseModel]]]):
        self.behave = behave
        self.seen: list[LoopRequest[BaseModel]] = []

    async def run[OutT: BaseModel](self, request: LoopRequest[OutT], capture: LoopCapture) -> LoopResult[OutT]:
        self.seen.append(request)
        return await self.behave(request, capture)


class _Traces:
    def __init__(self):
        self.recorded = []

    async def record(self, trace):
        self.recorded.append(trace)


class _Gw:
    """Supply the clock used by the scripted loop."""

    clock = FrozenClock()


def _usage() -> Usage:
    return Usage(tokens_in=120, tokens_out=30, cost_usd_micros=45, model="scripted:m")


async def test_instance_runs_against_neutral_loop():
    out = InstructionOut(instruction="Approach the door quietly.")
    traces = _Traces()

    async def behave(request, capture):
        capture.trace_json = '{"step": "prepare"}'
        return LoopResult(
            output=request.output_type.model_validate(out.model_dump()),
            requests=2,
            usage=_usage(),
        )

    loop = ScriptedLoop(behave)
    host = AgentHost(_Gw(), traces=traces, loop=loop)
    gm = await host.instance("gm", "gm_turn")
    ctx = CallContext(game_id="gam_1", seat_id="seat_1")
    result = await gm.run(
        prompt="Direction", instructions="You are the GM.", output_type=InstructionOut, ctx=ctx, tools=(RECALL,)
    )

    assert result.output == out
    [req] = loop.seen
    assert req.output_type is InstructionOut and req.purpose == "gm_turn"
    assert req.instructions == "You are the GM." and [t.name for t in req.tools] == ["recall"]
    assert req.name == "gm.seat_1" and req.ctx.game_id == "gam_1"
    [trace] = traces.recorded
    assert trace is result.trace
    assert trace.messages_json == '{"step": "prepare"}'
    assert (trace.outcome, trace.requests, trace.tokens_in, trace.loop) == ("ok", 2, 120, "scripted")
    assert trace.output == {"instruction": "Approach the door quietly."} and trace.model == "scripted:m"


@pytest.mark.parametrize("limit", [0, 1])
async def test_exhausted_tool_budget_keeps_tool_definitions_stable(limit):
    from pydantic_ai import Agent
    from pydantic_ai.messages import ModelResponse, ToolCallPart
    from pydantic_ai.models.function import FunctionModel

    deps = TurnDeps(role="npc", ctx=CallContext(), config=AgentsConfig(), max_tool_calls=limit)
    host = _host(LOOK_AROUND, deps=deps)
    seen = []

    def model(messages, info):
        names = [tool.name for tool in info.function_tools]
        seen.append(names)
        if len(seen) == 1:
            return ModelResponse(parts=[ToolCallPart(names[0], {})])
        assert info.output_tools
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"speech": "I saw it."})])

    agent = Agent(
        FunctionModel(model),
        output_type=SpeechOut,
        deps_type=TurnDeps,
        tools=bind_tools(host),
    )
    result = await agent.run("Look first, then answer.", deps=deps)
    assert result.output.speech == "I saw it."
    assert seen == [[LOOK_AROUND.name], [LOOK_AROUND.name]]
    assert len(deps.tool_calls) == 1
    assert (deps.tool_calls[0].error == "limit") == (limit == 0)


async def test_template_model_overrides_only_the_effective_context():
    from fireside_models.agents import AgentTemplate

    class _Templates:
        async def get(self, role):
            return AgentTemplate(role=role, model="test:strong", system_prompt="Keep it brief.")

    async def behave(request, capture):
        return LoopResult(output=SpeechOut(speech="Yes."), requests=1, usage=_usage())

    loop = ScriptedLoop(behave)
    host = AgentHost(_Gw(), templates=_Templates(), loop=loop)
    npc = await host.instance("npc", "seat_turn")
    ctx = CallContext(game_id="gam_1", seat_id="seat_1")
    await npc.run(prompt="Your turn.", instructions="You are Mara.", output_type=SpeechOut, ctx=ctx)
    [req] = loop.seen
    assert req.ctx.model_override == "test:strong" and req.deps.ctx.model_override is None
    assert req.instructions == "You are Mara.\n\nKeep it brief."


async def test_a_caller_that_places_the_template_prompt_itself_sends_its_instructions_as_given():
    from fireside_models.agents import AgentTemplate

    class _Templates:
        async def get(self, role):
            return AgentTemplate(role=role, model="test:strong", system_prompt="Keep it brief.")

    async def behave(request, capture):
        return LoopResult(output=SpeechOut(speech="Yes."), requests=1, usage=_usage())

    loop = ScriptedLoop(behave)
    host = AgentHost(_Gw(), templates=_Templates(), loop=loop)
    gm = await host.instance("gm", "gm_turn")
    assembled = "<engine_kernel>\nRules.\n</engine_kernel>\n\n<user_preferences>\nKeep it brief.\n</user_preferences>"
    await gm.run(
        prompt="Your beat.",
        instructions=assembled,
        output_type=SpeechOut,
        ctx=CallContext(game_id="gam_1"),
        append_template_prompt=False,
    )
    [req] = loop.seen
    # The template still chooses the model; its prompt is not appended a second time.
    assert req.ctx.model_override == "test:strong"
    assert req.instructions == assembled


async def test_neutral_loop_failure_keeps_partial_observation():
    traces = _Traces()
    primary = RuntimeError("synthetic harness failure")

    async def behave(request, capture):
        capture.requests = 1
        capture.usage = _usage()
        capture.trace_json = '{"partial": true}'
        raise primary

    host = AgentHost(_Gw(), traces=traces, loop=ScriptedLoop(behave))
    gm = await host.instance("gm", "gm_turn")
    with pytest.raises(RuntimeError) as exc:
        await gm.run(
            prompt="Direction",
            instructions="You are the GM.",
            output_type=InstructionOut,
            ctx=CallContext(game_id="gam_1"),
        )
    assert exc.value is primary

    [trace] = traces.recorded
    assert trace.outcome == "failed" and trace.output is None
    assert (trace.requests, trace.tokens_in) == (1, 120)
    assert trace.messages_json == '{"partial": true}'
    assert trace.error == "RuntimeError: synthetic harness failure"


async def test_neutral_loop_cancellation_marks_trace_cancelled():
    traces = _Traces()

    async def behave(request, capture):
        capture.requests = 0
        raise DomainError(ErrorCode.E_CANCELLED, "Cancelled by user")

    host = AgentHost(_Gw(), traces=traces, loop=ScriptedLoop(behave))
    gm = await host.instance("gm", "gm_turn")
    with pytest.raises(DomainError):
        await gm.run(
            prompt="Direction",
            instructions="You are the GM.",
            output_type=InstructionOut,
            ctx=CallContext(game_id="gam_1"),
        )
    [trace] = traces.recorded
    assert trace.outcome == "cancelled"
    assert trace.error and trace.error.startswith("E_CANCELLED")


def test_build_loop_registry():
    import fireside_agents.loops as loops_mod

    with pytest.raises(DomainError) as exc:
        build_loop("claude_code", gateway=None)
    assert exc.value.details["loop"] == "claude_code"

    assert isinstance(build_loop("pydantic_ai", gateway=None), PydanticAiLoop)
    assert loops_mod.loop_available("pydantic_ai") and not loops_mod.loop_available("kimi_code")

    from fireside_agents.config import AgentsConfig

    assert AgentsConfig().loop == "pydantic_ai"
    with pytest.raises(PydanticValidationError):
        AgentsConfig(loop="claude_code")
    assert AgentHost(_Gw()).loop_for(default_template("npc")).name == "pydantic_ai"


def test_template_loop_selects_harness_and_override_wins():
    from fireside_models.agents import AgentTemplate

    host = AgentHost(_Gw())
    assert host.loop_for(AgentTemplate(role="gm", loop="pydantic_ai")).name == "pydantic_ai"
    scripted = ScriptedLoop(None)
    assert AgentHost(_Gw(), loop=scripted).loop_for(AgentTemplate(role="gm", loop="pydantic_ai")) is scripted


def test_context_model_resolves_through_gateway():
    from types import SimpleNamespace

    from fireside_models.agents import AgentTemplate
    from fireside_kernel.errors import ProviderError
    from fireside_models.llm import ModelSpec

    known_spec = ModelSpec(id="openai:gpt-4.1", provider="openai", context_window=1_000_000)

    class NoModelGw(_Gw):
        catalog = SimpleNamespace(get=lambda model_id: known_spec if model_id == known_spec.id else None)

        def resolve_model(self, purpose, ctx):
            raise ProviderError(ErrorCode.E_PROVIDER_UNAVAILABLE, "No text provider available")

    gw = NoModelGw()
    ctx = CallContext(game_id="gam_1")

    def agent(**template: object) -> AgentTemplate:
        return AgentTemplate(role="npc", **template)

    host = AgentHost(gw)
    with pytest.raises(ProviderError):
        host.context_model(agent(), "seat_turn", ctx)
    scripted = ScriptedLoop(None)
    with pytest.raises(ProviderError):
        AgentHost(gw, loop=scripted).context_model(agent(loop="pydantic_ai"), "seat_turn", ctx)


async def test_probe_loop_reports_install_and_gateway(monkeypatch):
    from types import SimpleNamespace

    from fireside_agents.loops import probe_loop
    from fireside_llm.config import ModelDefaults

    def router(forced: str | None, default: str) -> SimpleNamespace:
        return SimpleNamespace(
            policy=SimpleNamespace(force_model=forced),
            effective_defaults=lambda: ModelDefaults(default=default),
        )

    gw = SimpleNamespace(router=router(None, ""))
    builtin = await probe_loop("pydantic_ai", gw)
    assert (builtin.installed, builtin.ready, builtin.auth) == (True, False, "gateway")
    gw.router = router(None, "anthropic:claude-sonnet-4-5")
    assert (await probe_loop("pydantic_ai", gw)).ready  # type: ignore[arg-type]
    gw.router = router("test:default", "")
    assert "test:default" in (await probe_loop("pydantic_ai", gw)).detail  # type: ignore[arg-type]
    with pytest.raises(DomainError):
        await probe_loop("kimi_code", gw)  # type: ignore[arg-type]


def test_a_session_keeps_the_run_prompt_without_its_ephemeral_tail():
    from dataclasses import replace

    from pydantic_ai.messages import CachePoint, ModelRequest, ModelResponse, TextPart, UserPromptPart

    from fireside_agents.loops.pydantic_ai import _durable, _user_prompt

    deps = TurnDeps(role="npc", ctx=CallContext(), config=AgentsConfig(), max_tool_calls=1)
    bare = LoopRequest(
        purpose="seat_turn",
        name="npc.seat_1",
        prompt="Your turn.",
        instructions="You are Mara.",
        output_type=str,
        tools=(),
        harness=default_template("npc").harness,
        ctx=CallContext(game_id="gam_1", seat_id="seat_1"),
        deps=deps,
        max_tool_calls=1,
    )
    noted = replace(bare, ephemeral_prompt="Pay the ferryman.")
    # The ephemeral prompt follows the prompt behind a cache point; without one the prompt goes alone.
    assert _user_prompt(bare) == "Your turn."
    sent = _user_prompt(noted)
    assert sent == ["Your turn.", CachePoint(), "Pay the ferryman."]
    # A prompt that marks its own cache point earlier in the history is not this run's tail and stays as it was.
    earlier = ModelRequest(parts=[UserPromptPart(content=["Earlier.", CachePoint(), "Kept."])])
    run = [
        earlier,
        ModelResponse(parts=[TextPart("Noted.")]),
        ModelRequest(parts=[UserPromptPart(content=sent)]),
        ModelResponse(parts=[TextPart("<speech>Aye.</speech>")]),
    ]
    kept = _durable(run, noted)
    assert [kept[0], kept[1], kept[3]] == [run[0], run[1], run[3]] and kept[0] is earlier
    assert isinstance(kept[2], ModelRequest) and [p.content for p in kept[2].parts] == ["Your turn."]
    # Without an ephemeral prompt the run's messages are its session as they stand.
    assert _durable(run, bare) is run


@pytest.mark.parametrize(
    ("model_id", "purpose", "ephemeral", "existing_thread", "llm_kwargs", "expected_effort"),
    [
        ("openai:gpt-6-luna", "gm_prep", False, False, {}, "low"),
        ("openai:gpt-6-luna", "gm_turn", False, False, {}, "medium"),
        ("openai:gpt-6-luna", "gm_voice", True, True, {}, "medium"),
        ("openai:gpt-6-luna", "seat_turn", False, False, {}, "none"),
        ("openai:gpt-6.1-sol", "seat_turn", False, False, {}, "low"),
        ("openai:gpt-6-luna", "gm_prep", False, True, {"reasoning_efforts": {"gm_prep": "high"}}, "high"),
        ("openai:gpt-6-luna", "authoring_chat", False, False, {}, None),
        ("openai:gpt-6-luna", "gm_prep", False, False, {"thinking": False}, None),
        ("openai:gpt-4.1-mini", "gm_turn", False, False, {}, None),
    ],
    ids=[
        "luna-gm-prep-low",
        "luna-gm-turn-medium",
        "luna-gm-voice-fork-medium",
        "luna-seat-none",
        "sol-seat-clamped-low",
        "explicit-override-resume-high",
        "non-play-omits-effort",
        "thinking-bool-defers-codex",
        "non-reasoning-model-omits-effort",
    ],
)
async def test_codex_loop_forwards_resolved_reasoning_effort_or_omits_when_unset(
    tmp_path, monkeypatch, model_id, purpose, ephemeral, existing_thread, llm_kwargs, expected_effort
):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace

    from fireside_agents.loop import Conversation
    from fireside_agents.loops import codex as codex_mod
    from fireside_llm.config import LlmConfig, ModelConfig, ModelDefaults, ProviderConfig
    from fireside_llm.models.catalog import ModelCatalog
    from fireside_llm.purposes import as_purpose
    from fireside_llm.routing import Router, RoutingPolicy
    from fireside_llm._pai import openai_reasoning_effort
    from fireside_models.llm import Purpose as LlmPurpose

    rpc_calls: list[tuple[str, dict]] = []

    class FakeServer:
        cwd = str(tmp_path)

        def __init__(self) -> None:
            self._events = iter(
                [
                    {
                        "method": "item/completed",
                        "params": {"turnId": "turn_1", "item": {"type": "agentMessage", "text": "Done."}},
                    },
                    {"method": "turn/completed", "params": {"turn": {"id": "turn_1", "status": "completed"}}},
                ]
            )

        async def rpc(self, method: str, **params: object) -> dict:
            rpc_calls.append((method, dict(params)))
            if method == "thread/list":
                data = [{"id": "thr_parent", "name": params["searchTerm"]}] if existing_thread else []
                return {"data": data}
            if method in ("thread/start", "thread/resume", "thread/fork"):
                return {"thread": {"id": "thr_1"}, "model": params["model"]}
            if method == "turn/start":
                return {"turn": {"id": "turn_1"}}
            return {}

        async def receive(self) -> dict:
            return next(self._events)

        async def send(self, **message: object) -> None:
            pass

    @asynccontextmanager
    async def fake_server(model: str):
        yield FakeServer()

    monkeypatch.setattr(codex_mod, "_server", fake_server)

    api_model = model_id.partition(":")[2]
    efforts = {LlmPurpose(k): v for k, v in llm_kwargs.pop("reasoning_efforts", {}).items()}
    llm_cfg = LlmConfig(
        providers={"openai": ProviderConfig(kind="openai")},
        models={model_id: ModelConfig(provider="openai", model=api_model, tools=True)},
        slots=ModelDefaults(default=model_id),
        reasoning_efforts=efforts,
        **llm_kwargs,
    )
    catalog = ModelCatalog(llm_cfg, adapter_for=lambda _: None, has_key=lambda _: True, clock=FrozenClock())
    router = Router(RoutingPolicy.from_config(llm_cfg), catalog)

    class _NoopSlot:
        async def __aenter__(self):
            return None

        async def __aexit__(self, *_):
            return None

    class _FakeLedger:
        async def safe_record(self, _rec):
            return None

    gateway = SimpleNamespace(
        config=llm_cfg,
        router=router,
        catalog=catalog,
        clock=FrozenClock(),
        secrets=SimpleNamespace(home=tmp_path),
        limiter=SimpleNamespace(slot=lambda _p: _NoopSlot()),
        ledger=_FakeLedger(),
        require_tool_model=lambda mid: catalog.require(mid),
        reasoning_effort=lambda p, s: openai_reasoning_effort(llm_cfg, as_purpose(p), s),
    )

    deps = TurnDeps(role="gm", ctx=CallContext(game_id="gam_1", seat_id="seat_1"), config=AgentsConfig())
    request = LoopRequest(
        purpose=purpose,
        name=f"gm.{purpose}",
        prompt="Run.",
        instructions="You are the host.",
        output_type=str,
        tools=(),
        harness=default_template("gm").harness,
        ctx=CallContext(game_id="gam_1", seat_id="seat_1"),
        deps=deps,
        max_tool_calls=4,
        ephemeral=ephemeral,
    )
    conv = Conversation(key="gam_1:gm") if existing_thread else None
    result = await codex_mod.CodexLoop(gateway).agent(conv).run(request, LoopCapture())  # type: ignore[arg-type]
    assert result.output == "Done."

    open_method, open_params = next(
        (m, p) for m, p in rpc_calls if m in ("thread/start", "thread/resume", "thread/fork")
    )
    _, turn_params = next((m, p) for m, p in rpc_calls if m == "turn/start")
    if existing_thread:
        assert open_method == ("thread/fork" if ephemeral else "thread/resume")
    else:
        assert open_method == "thread/start"

    if expected_effort is None:
        assert "config" not in open_params
        assert "effort" not in turn_params
    else:
        assert open_params["config"] == {"model_reasoning_effort": expected_effort}
        assert turn_params["effort"] == expected_effort
