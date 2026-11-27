"""Role templates, tool output limits and context compaction."""

from __future__ import annotations

import pytest
from fireside.agents.host import AgentHost
from fireside.agents.config import AgentsConfig
from fireside.agents.service.templates import AgentTemplateService, RepoTemplateSource
from fireside.agents.loops.pydantic_ai import TurnSpillStore, bind_tools, build_capabilities
from fireside_models.agents import AgentTemplate, HarnessSettings
from fireside.agents.defaults import default_template
from fireside.agents.tool_host import ToolHost
from fireside.agents.tools import TurnDeps, define_tool
from fireside_kernel.errors import DomainError
from fireside_models.llm import CallContext
from fireside.store.testing import make_env
from pydantic_ai import Agent
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai_harness.compaction import TieredCompaction
from pydantic_ai_harness.tool_output_limits import GREP_TOOL_NAME, READ_TOOL_NAME, ToolOutputLimits


@pytest.fixture
async def env(tmp_path):
    e = await make_env(tmp_path)
    yield e
    await e.db.dispose()


def test_system_prompt_follows_the_base_instructions():
    template = AgentTemplate(role="npc", system_prompt="Speak briefly.")
    assert template.instructions("Base instructions") == "Base instructions\n\nSpeak briefly."
    assert default_template("npc").instructions("Base instructions") == "Base instructions"


async def test_template_crud_and_validation(env):
    async with env.write() as u:
        t = await (await env.load(AgentTemplateService)).update_template(
            "gm", model="anthropic:claude-x", system_prompt="Write with restraint.", harness={"compact": False}
        )
    assert t.version == 2 and t.model == "anthropic:claude-x" and not t.harness.compact and t.harness.spill
    async with env.write() as u:
        t = await (await env.load(AgentTemplateService)).update_template(
            "gm", harness={"spill_over_chars": 2000}, model=""
        )
    assert t.model is None and not t.harness.compact and t.harness.spill_over_chars == 2000
    async with env.read() as u:
        assert (await (await env.load(RepoTemplateSource)).get("gm")) == t
        assert (await (await env.load(AgentTemplateService)).get_template("npc")) == default_template("npc")
    with pytest.raises(DomainError):
        async with env.write() as u:
            await (await env.load(AgentTemplateService)).update_template("gm", tools=["recall"])
    with pytest.raises(DomainError):
        async with env.write() as u:
            await (await env.load(AgentTemplateService)).update_template("gm", harness={"compact_target_fraction": 5})
    async with env.write() as u:
        assert await (await env.load(AgentTemplateService)).reset_template("gm") == default_template("gm")
    async with env.read() as u:
        assert await (await env.load(RepoTemplateSource)).get("gm") is None


async def test_host_builds_instances_from_template(env):
    async with env.write() as u:
        await (await env.load(AgentTemplateService)).update_template(
            "gm", model="test:default", system_prompt="Template prompt"
        )
    host = AgentHost(gateway=None, templates=await env.load(RepoTemplateSource))
    gm = await host.instance("gm", "gm_turn")
    assert gm.template.system_prompt == "Template prompt"
    assert "Template prompt" in gm.template.instructions("Base")


# ---------------------------------------------------------------- harness
def test_build_capabilities_respects_settings():
    caps = build_capabilities(HarnessSettings(), context_window=200_000, supports_tools=True, has_tools=True)
    assert [type(c) for c in caps] == [ToolOutputLimits, TieredCompaction]
    no_tools = build_capabilities(HarnessSettings(), context_window=200_000, supports_tools=False, has_tools=True)
    assert [type(c) for c in no_tools] == [TieredCompaction]
    empty_catalog = build_capabilities(HarnessSettings(), context_window=200_000, supports_tools=True, has_tools=False)
    assert [type(c) for c in empty_catalog] == [TieredCompaction]
    off = HarnessSettings(spill=False, compact=False)
    assert build_capabilities(off, context_window=1, supports_tools=True, has_tools=True) == []


async def test_turn_spill_store_is_scoped_to_one_turn():
    a, b = TurnSpillStore(), TurnSpillStore()
    assert not a
    handle = await a.write("k1", b"payload")
    assert bool(a) and not b
    assert await a.read(handle) == b"payload"
    with pytest.raises(FileNotFoundError):
        await b.read(handle)


async def test_harness_capabilities_reach_the_model_and_keep_spill_readers_after_budget():
    seen_tools: list[set[str]] = []
    seen_returns: list[str] = []
    big = "X" * 20_000

    async def look(deps: TurnDeps) -> str:
        """Look into the distance."""
        return big

    deps = TurnDeps(role="npc", ctx=CallContext(), config=AgentsConfig(), max_tool_calls=1)
    host = ToolHost((define_tool(look),), deps)
    store = TurnSpillStore()

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        tools = {t.name for t in info.function_tools}
        seen_tools.append(tools)
        returns = [p for m in messages if isinstance(m, ModelRequest) for p in m.parts if isinstance(p, ToolReturnPart)]
        if not returns:
            return ModelResponse(parts=[ToolCallPart("look", {})])
        seen_returns.append(str(returns[-1].content))
        return ModelResponse(parts=[TextPart("OK")])

    caps = build_capabilities(
        HarnessSettings(spill_over_chars=1_000, spill_preview_chars=200),
        context_window=200_000,
        supports_tools=True,
        has_tools=True,
        spill_store=store,
    )
    agent: Agent[TurnDeps, str] = Agent(
        FunctionModel(model),
        deps_type=TurnDeps,
        tools=bind_tools(host),
        capabilities=caps,
    )

    result = await agent.run("Start", deps=deps)
    assert result.output == "OK"
    assert {READ_TOOL_NAME, GREP_TOOL_NAME, "look"} <= seen_tools[0]
    assert seen_tools[1] == seen_tools[0]
    assert len(seen_returns[0]) < len(big) and READ_TOOL_NAME in seen_returns[0]


async def test_terminal_tool_accepts_a_seat_action_without_a_second_request():
    from fireside.agents.loops.pydantic_ai import terminal_output

    published = []

    async def act(deps: TurnDeps, speech: str = "", action: str = "") -> str:
        """Publish the seat contribution."""
        published.append((speech, action))
        return "Published."

    deps = TurnDeps(role="player", ctx=CallContext(), config=AgentsConfig())
    host = ToolHost((define_tool(act, terminal=True),), deps)

    def model(messages, info):
        assert [t.name for t in info.output_tools] == ["act"]
        assert not published
        return ModelResponse(parts=[ToolCallPart("act", {"action": "Listen."})])

    agent = Agent(
        FunctionModel(model),
        output_type=[str, terminal_output(host, host.tools[0])],
        tools=bind_tools(host),
        end_strategy="exhaustive",
    )
    result = await agent.run("Your turn.")
    assert result.output == "Published." and result.usage.requests == 1
    assert published == [("", "Listen.")]
    assert result.all_messages()[-1].parts[0].tool_name == "act"


@pytest.mark.parametrize("role,focus", [("gm", "who knows each secret"), ("player", "witnessed events")])
async def test_window_compaction_persists_role_summary_and_recent_turns(role, focus):
    from pydantic_ai.messages import CompactionPart, ModelMessagesTypeAdapter, UserPromptPart

    history = []
    for turn in range(12):
        history.extend(
            [
                ModelRequest(parts=[UserPromptPart(f"Recorded beat {turn}. " + "Distant tower. " * 80)]),
                ModelResponse(parts=[TextPart(f"Decision {turn}.")]),
            ]
        )
    seen_prompts = []

    def model(messages, info):
        prompts = [p.content for m in messages for p in m.parts if isinstance(p, UserPromptPart)]
        seen_prompts.extend(prompts)
        if any(focus in str(prompt) for prompt in prompts):
            return ModelResponse(parts=[TextPart("A quiet tower. The cast has reached the gate.")])
        return ModelResponse(parts=[TextPart("Continue at the gate.")])

    caps = build_capabilities(
        HarnessSettings(compact_target_fraction=0.5, compact_keep_messages=2),
        context_window=2048,
        supports_tools=False,
        role=role,
    )
    agent = Agent(FunctionModel(model), capabilities=caps)
    result = await agent.run("Latest beat.", message_history=history)
    restored = ModelMessagesTypeAdapter.validate_json(result.all_messages_json())
    assert len(restored) < len(history)
    assert any(isinstance(part, CompactionPart) and "quiet tower" in part.content for m in restored for part in m.parts)
    assert any(focus in str(p) for p in seen_prompts)
    assert "Latest beat." in result.all_messages_json().decode()


def test_model_switch_keeps_dialogue_and_tool_pairs_without_provider_artifacts():
    from fireside.agents.loops.pydantic_ai import _portable
    from pydantic_ai.messages import ThinkingPart

    old = [
        ModelResponse(
            parts=[
                ThinkingPart(content="Private chain", signature="opaque", provider_name="previous"),
                ToolCallPart(
                    "read_doc",
                    {"path": "opening"},
                    tool_call_id="pair1",
                    id="opaque_item",
                    provider_name="previous",
                    provider_details={"origin": "previous"},
                ),
            ],
            provider_name="previous",
            provider_response_id="opaque_response",
        ),
        ModelRequest(parts=[ToolReturnPart("read_doc", "A quiet tower.", "pair1")]),
        ModelResponse(parts=[TextPart("At the gate.")]),
    ]
    response, returned, dialogue = _portable(old)
    assert list(response.parts) == [ToolCallPart("read_doc", {"path": "opening"}, tool_call_id="pair1")]
    assert response.provider_response_id is None
    assert returned.parts[0].tool_call_id == "pair1" and dialogue.parts[0].content == "At the gate."
    assert old[0].provider_response_id == "opaque_response"
