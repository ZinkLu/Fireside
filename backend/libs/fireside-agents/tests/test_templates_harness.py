"""角色模板 ⊕ 档案（D-057）与 harness 能力（技能、工具结果外溢、自动压缩；20-agents.md §4.8）。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fireside_agents import AgentHost
from fireside_agents.application import AgentTemplateService, RepoTemplateSource
from fireside_agents.harness import available_skills, skill_libraries
from fireside_agents.loops.pydantic_ai import TurnSpillStore, build_capabilities
from fireside_agents.model import (
    AgentProfile,
    AgentTemplate,
    EffectiveAgent,
    HarnessSettings,
    MonologuePolicy,
    default_template,
)
from fireside_kernel.errors import DomainError
from fireside_store.testing import make_env
from pydantic_ai import Agent
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai_harness.compaction import TieredCompaction
from pydantic_ai_harness.skills import Skills
from pydantic_ai_harness.tool_output_limits import ToolOutputLimits


@pytest.fixture
async def env(tmp_path):
    e = await make_env(tmp_path)
    yield e
    await e.db.dispose()


def _profile(**kw: object) -> AgentProfile:
    base: dict[str, object] = {"id": "agp_1", "channel_id": "chn_1", "role": "actor", "seat_id": "seat_1"}
    return AgentProfile(**{**base, **kw})  # type: ignore[arg-type]


def _skill(root: Path, lib: str, name: str, description: str, body: str = "正文") -> None:
    d = root / lib / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {description}\n---\n{body}\n", encoding="utf-8")


# ---------------------------------------------------------------- 模板 ⊕ 档案
def test_model_precedence_profile_over_template_and_key_act():
    t = AgentTemplate(role="actor", model="anthropic:t-model", key_act_model="anthropic:t-key")
    assert EffectiveAgent(t, _profile()).model_for(key_act=False) == "anthropic:t-model"
    assert EffectiveAgent(t, _profile()).model_for(key_act=True) == "anthropic:t-key"
    p = _profile(model="openai:p-model")
    assert EffectiveAgent(t, p).model_for(key_act=False) == "openai:p-model"
    assert EffectiveAgent(t, p).model_for(key_act=True) == "anthropic:t-key"  # 命门幕模型仍跟模板
    assert EffectiveAgent(default_template("actor"), _profile()).model_for(key_act=True) is None  # 交给缺省槽位


def test_system_prompt_is_composed_in_order():
    t = AgentTemplate(role="actor", system_prompt="模板：说话要短。")
    p = _profile(worldview="世界是灰的", style="冷淡", instructions="别提过去")
    text = EffectiveAgent(t, p).system_prompt("基础指令")
    order = [text.index(x) for x in ("基础指令", "模板：说话要短。", "世界是灰的", "冷淡", "别提过去")]
    assert order == sorted(order)


def test_tools_profile_then_template_then_builtin():
    t = AgentTemplate(role="actor", tools=("recall",))
    assert EffectiveAgent(t, _profile()).tools == ("inner_monologue", "recall")  # on_demand 独白补上
    assert EffectiveAgent(t, _profile(tools=("look_around",))).tools == ("inner_monologue", "look_around")
    off = _profile(monologue=MonologuePolicy(mode="off"))
    assert "inner_monologue" not in EffectiveAgent(default_template("actor"), off).tools


async def test_template_crud_and_validation(env):
    async with env.write() as u:
        t = await (await env.load(AgentTemplateService)).update_template(
            "narrator", model="anthropic:claude-x", system_prompt="写得克制", harness={"compact": False}
        )
    assert t.version == 2 and t.model == "anthropic:claude-x" and not t.harness.compact and t.harness.spill
    async with env.write() as u:
        t = await (await env.load(AgentTemplateService)).update_template(
            "narrator", harness={"spill_over_chars": 2000}, model=""
        )
    assert t.model is None and not t.harness.compact and t.harness.spill_over_chars == 2000  # 部分更新
    async with env.read() as u:
        assert (await (await env.load(RepoTemplateSource)).get("narrator")) == t
        assert (await (await env.load(AgentTemplateService)).get_template("director")) == default_template("director")
    with pytest.raises(DomainError):  # 作者视角的角色不能用角色视角的工具
        async with env.write() as u:
            await (await env.load(AgentTemplateService)).update_template("narrator", tools=["recall"])
    with pytest.raises(DomainError):
        async with env.write() as u:
            await (await env.load(AgentTemplateService)).update_template(
                "narrator", harness={"compact_target_fraction": 5}
            )
    async with env.write() as u:
        assert await (await env.load(AgentTemplateService)).reset_template("narrator") == default_template("narrator")
    async with env.read() as u:
        assert await (await env.load(RepoTemplateSource)).get("narrator") is None


async def test_host_builds_instances_from_template(env):
    async with env.write() as u:
        await (await env.load(AgentTemplateService)).update_template(
            "narrator", model="test:default", system_prompt="模板提示词"
        )
    host = AgentHost(gateway=None, templates=await env.load(RepoTemplateSource))
    narrator = await host.narrator("chn_1")
    assert narrator.agent.template.system_prompt == "模板提示词"
    assert "模板提示词" in narrator.instructions("基础")


# ---------------------------------------------------------------- harness
def test_skill_libraries_role_scoping_and_shadowing(tmp_path):
    builtin, home = tmp_path / "builtin", tmp_path / "home"
    _skill(builtin, "common", "subtext", "写潜台词")
    _skill(builtin, "actor", "accent", "带口音")
    _skill(builtin, "narrator", "pacing", "控制节奏")
    _skill(home, "common", "subtext", "我的潜台词")  # 覆盖内置的同名技能
    libs = skill_libraries([builtin, home], "actor")
    assert [(lib.root, sorted(lib.names), sorted(lib.shadowed)) for lib in libs] == [
        (builtin, ["accent"], ["subtext"]),
        (home, ["subtext"], []),
    ]
    info = {s.name: s for s in available_skills([builtin, home], "actor")}
    assert set(info) == {"accent", "subtext"} and info["subtext"].description == "我的潜台词"
    assert available_skills([tmp_path / "missing"], "actor") == []


def test_build_capabilities_respects_settings(tmp_path):
    _skill(tmp_path, "common", "subtext", "写潜台词")
    caps = build_capabilities(
        HarnessSettings(), role="actor", skill_roots=[tmp_path], context_window=200_000, supports_tools=True
    )
    assert [type(c) for c in caps] == [Skills, ToolOutputLimits, TieredCompaction]
    no_tools = build_capabilities(
        HarnessSettings(), role="actor", skill_roots=[tmp_path], context_window=200_000, supports_tools=False
    )
    assert [type(c) for c in no_tools] == [TieredCompaction]  # 技能与回读都要靠工具
    off = HarnessSettings(skills=False, spill=False, compact=False)
    assert build_capabilities(off, role="actor", skill_roots=[tmp_path], context_window=1, supports_tools=True) == []
    only_missing = HarnessSettings(skill_names=("nope",), spill=False, compact=False)
    assert (
        build_capabilities(only_missing, role="actor", skill_roots=[tmp_path], context_window=1, supports_tools=True)
        == []
    )


async def test_turn_spill_store_is_scoped_to_one_turn():
    a, b = TurnSpillStore(), TurnSpillStore()
    handle = await a.write("k1", b"payload")
    assert await a.read(handle) == b"payload"
    with pytest.raises(FileNotFoundError):  # 另一回合（另一席位）读不到
        await b.read(handle)


async def test_harness_capabilities_reach_the_model(tmp_path):
    """真跑一次 pydantic-ai：技能目录出现在指令里；超长工具结果被外溢成句柄，模型能用 read_tool_result 回读。"""
    _skill(tmp_path, "common", "subtext", "写潜台词", body="说一半，留一半。")
    seen: dict[str, object] = {}
    big = "雾" * 20_000

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        tools = {t.name for t in info.function_tools}
        seen.setdefault("tools", tools)
        seen.setdefault("instructions", info.instructions or "")
        returns = [p for m in messages if isinstance(m, ModelRequest) for p in m.parts if isinstance(p, ToolReturnPart)]
        if not returns:
            return ModelResponse(parts=[ToolCallPart("look", {})])
        seen["returned"] = str(returns[-1].content)
        return ModelResponse(parts=[TextPart("好")])

    caps = build_capabilities(
        HarnessSettings(spill_over_chars=1_000, spill_preview_chars=200),
        role="actor",
        skill_roots=[tmp_path],
        context_window=200_000,
        supports_tools=True,
    )
    agent: Agent[None, str] = Agent(FunctionModel(model), capabilities=caps)

    @agent.tool_plain
    def look() -> str:
        return big

    result = await agent.run("开始")
    assert result.output == "好"
    assert {"load_capability", "read_tool_result", "look"} <= set(seen["tools"])  # type: ignore[arg-type]
    assert "subtext" in str(seen["instructions"]) and "写潜台词" in str(seen["instructions"])
    returned = str(seen["returned"])
    assert len(returned) < len(big) and "read_tool_result" in returned
