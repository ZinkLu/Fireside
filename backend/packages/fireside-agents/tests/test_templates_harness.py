"""Role templates, tool output limits and context compaction."""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from fireside_agents.host import AgentHost
from fireside_agents.config import AgentRoleConfig, AgentsConfig
from fireside_agents.templates import ConfigTemplateSource
from fireside_agents.loops import async_compaction, pydantic_ai
from fireside_agents.loops.async_compaction import DEFAULT_SUMMARY_FOCUS, SUMMARY_PROMPT
from fireside_agents.loop import Conversation
from tests.support.background_jobs import BackgroundJobs
from fireside_models.agents import ConversationWindow
from fireside_agents.loops.pydantic_ai import (
    TurnSpillStore,
    bind_tools,
    build_capabilities,
)
from fireside_models.agents import AgentTemplate, HarnessSettings
from fireside_agents.defaults import default_template
from fireside_agents.tool_host import ToolHost
from fireside_agents.tools import TurnDeps, define_tool
from fireside_llm.config import LlmConfig, ModelConfig
from fireside_llm.gateway import build_gateway
from fireside_llm.secrets import InMemorySecretsStore
from fireside_llm.testing import OfflineResponder, TestProviderControl
from fireside_store.orm.transaction import transaction_scope
from fireside_models.llm import CallContext, Purpose
from tests.support.env import make_env
from pydantic_ai import Agent
from pydantic_ai.messages import (
    CompactionPart,
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai_harness.tool_output_limits import GREP_TOOL_NAME, READ_TOOL_NAME, ToolOutputLimits

#: Every summary request opens with this line, whatever its focus.
SUMMARY_OPENING = SUMMARY_PROMPT.split("\n", 1)[0]
#: A caller's focus; its braces must reach the summarizer as written.
FOCUS = "Keep every {ledger} total exactly, and who holds the tower key."


@pytest.fixture
async def env(tmp_path):
    e = await make_env(tmp_path)
    yield e
    await e.db.dispose()


def test_system_prompt_follows_the_base_instructions():
    template = AgentTemplate(role="npc", system_prompt="Speak briefly.")
    assert template.instructions("Base instructions") == "Base instructions\n\nSpeak briefly."
    assert default_template("npc").instructions("Base instructions") == "Base instructions"


async def test_yaml_template_and_validation():
    config = AgentsConfig(
        roles={
            "gm": AgentRoleConfig(
                model="anthropic:claude-x",
                system_prompt="Write with restraint.",
                compact=False,
                spill_over_chars=2000,
            )
        }
    )
    source = ConfigTemplateSource(config)
    template = await source.get("gm")
    assert template is not None
    assert template.model == "anthropic:claude-x" and not template.harness.compact
    assert template.harness.spill and template.harness.spill_over_chars == 2000
    assert await source.get("npc") is None
    with pytest.raises(ValueError):
        AgentsConfig.model_validate({"roles": {"gm": {"tools": ["recall"]}}})
    with pytest.raises(ValueError):
        AgentsConfig.model_validate({"roles": {"gm": {"compact_target_fraction": 5}}})


async def test_host_builds_instances_from_template():
    config = AgentsConfig(roles={"gm": {"model": "test:default", "system_prompt": "Template prompt"}})
    host = AgentHost(gateway=None, templates=ConfigTemplateSource(config))
    gm = await host.instance("gm", "gm_turn")
    assert gm.template.system_prompt == "Template prompt"
    assert "Template prompt" in gm.template.instructions("Base")


# ---------------------------------------------------------------- harness
def test_build_capabilities_respects_settings():
    caps = build_capabilities(HarnessSettings(), has_tools=True)
    assert [type(c) for c in caps] == [ToolOutputLimits]
    empty_catalog = build_capabilities(HarnessSettings(), has_tools=False)
    assert empty_catalog == []
    off = HarnessSettings(spill=False, compact=False)
    assert build_capabilities(off, has_tools=True) == []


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


def _long_history(beats: int = 12) -> list[ModelMessage]:
    history: list[ModelMessage] = []
    for turn in range(beats):
        history.extend(
            [
                ModelRequest(parts=[UserPromptPart(f"Recorded beat {turn}. " + "Distant tower. " * 80)]),
                ModelResponse(parts=[TextPart(f"Decision {turn}.")]),
            ]
        )
    return history


def _assert_summarized_with(focus: str, request: str) -> None:
    """The caller's focus reached the summarizer as written, braces included; without one, the generic default did."""
    assert request.startswith(SUMMARY_OPENING)
    assert (focus or DEFAULT_SUMMARY_FOCUS) in request
    assert (DEFAULT_SUMMARY_FOCUS in request) is not bool(focus)


@contextmanager
def _answering(purpose: Purpose, respond: OfflineResponder) -> Iterator[None]:
    """Answer the offline provider's requests for one purpose with `respond`, then restore the earlier responder."""
    earlier = TestProviderControl.responder(purpose)
    TestProviderControl.register_responder(purpose, respond)
    try:
        yield
    finally:
        if earlier is None:
            TestProviderControl.unregister_responder(purpose)
        else:
            TestProviderControl.register_responder(purpose, earlier)


def _gateway(env, *, context_window: int = 128_000):
    """The offline provider behind one test model with the given context window, for every purpose."""
    return build_gateway(
        LlmConfig(
            model="test:window",
            models={"test:window": ModelConfig(provider="test", model="window", context_window=context_window)},
        ),
        repos=env.repos,
        transaction=transaction_scope,
        clock=env.clock,
        secrets=InMemorySecretsStore(),
    )


@pytest.mark.parametrize("focus", ["", FOCUS])
async def test_background_compaction_summarizes_with_the_focus_and_appends_the_private_records(env, focus):
    requests: list[str] = []
    records = '{"notebook": "Keep the {ledger} as written."}'

    def summarize(messages, seed):
        requests.append(messages[-1].content)
        return "A quiet tower."

    async def private_records() -> str:
        return records

    class Windows:
        window = ConversationWindow(
            model_id="test:window", messages_json=ModelMessagesTypeAdapter.dump_json(_long_history()).decode()
        )

        async def load(self, key):
            return self.window

        async def save(self, key, window, *, previous, after_commit):
            assert previous == self.window
            self.window = window
            await after_commit(window)

        async def splice(self, key, snapshot, compacted_json):
            spliced = snapshot.splice(compacted_json, self.window.messages_json)
            assert spliced is not None
            self.window = self.window.model_copy(update={"messages_json": spliced})
            return True

    windows, jobs = Windows(), BackgroundJobs()
    host = AgentHost(
        _gateway(env),
        windows=windows,
        templates=ConfigTemplateSource(
            AgentsConfig(roles={"npc": AgentRoleConfig(compact_trigger_tokens=1000, compact_keep_messages=2)})
        ),
    )
    instance = await host.instance("npc", Purpose.seat_turn.value)
    agent = await host.agent(
        "npc",
        Conversation(key="tower", spawn=jobs.spawn, private_records=private_records, compaction_focus=lambda: focus),
    )
    with _answering(Purpose.compact, summarize), _answering(Purpose.seat_turn, lambda messages, seed: "At the gate."):
        result = await instance.run(
            prompt="Latest beat.", instructions="Continue.", output_type=str, ctx=CallContext(), agent=agent
        )
        await result.commit()
        await jobs.finish()
    [request] = requests
    _assert_summarized_with(focus, request)
    restored = ModelMessagesTypeAdapter.validate_json(windows.window.messages_json)
    [summary] = [p.content for m in restored for p in m.parts if isinstance(p, CompactionPart)]
    assert "Latest beat." in windows.window.messages_json
    assert summary == f"A quiet tower.\n\nCurrent private records\n{records}"


#: Words that belong to the tabletop callers, never to the generic loop's prose.
TABLETOP_WORDS = {
    "adventure",
    "alliances",
    "clue",
    "clues",
    "director",
    "game",
    "gm",
    "notebook",
    "npc",
    "player",
    "players",
    "ruling",
    "rulings",
    "scene",
    "seat",
    "seats",
    "secret",
    "table",
    "tabletop",
    "witnessed",
}


def test_the_generic_loop_carries_no_tabletop_wording():
    """Callers supply any domain focus; the loop's summary request, default focus and comments name no table role."""
    for module in (pydantic_ai, async_compaction):
        words = set(re.findall(r"\b[a-z]+\b", Path(module.__file__).read_text("utf-8").lower()))
        assert not words & TABLETOP_WORDS, module.__name__


def test_saved_history_normalizes_only_empty_thinking_and_preserves_other_parts():
    from pydantic_ai.messages import ThinkingPart

    empty = ThinkingPart(content="", signature="one")
    kept = ThinkingPart(content="Keep this part.")
    mixed: list[ModelMessage] = [ModelResponse(parts=[empty, kept])]
    assert pydantic_ai._cap_empty_thinking(mixed) is mixed

    second = ThinkingPart(content="", signature="two")
    third = ThinkingPart(content="", signature="three")
    call = ToolCallPart("read_doc", {"path": "opening"})
    original = ModelResponse(parts=[empty, kept, second, third, call])
    closing, capped = pydantic_ai._cap_empty_thinking([ModelResponse(parts=[empty]), original])
    assert list(closing.parts) == [TextPart("Done.")]
    assert list(capped.parts) == [empty, kept, second, call]
    assert list(original.parts) == [empty, kept, second, third, call]


def test_model_switch_keeps_dialogue_and_tool_pairs_without_provider_artifacts():
    from fireside_agents.loops.pydantic_ai import _portable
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


@pytest.mark.parametrize(
    "stored",
    [
        None,
        ConversationWindow(model_id="test:other", messages_json="[]"),
    ],
)
async def test_skipped_background_compaction_records_no_trace(env, stored):
    from fireside_agents.loops.async_compaction import AsyncCompaction, CompactionSettings

    traces = []

    class Windows:
        async def load(self, key):
            return stored

        async def save(self, key, window, *, previous, after_commit=None):
            return window

        async def splice(self, key, snapshot, compacted_json):
            return False

    async def record(trace):
        traces.append(trace)

    compaction = AsyncCompaction(Conversation(key="tower"), Windows(), _gateway(env), record)
    settings = CompactionSettings("npc", "npc.tower", CallContext(), HarnessSettings(), 4000)
    await compaction._run("test:window", settings)
    assert traces == []
