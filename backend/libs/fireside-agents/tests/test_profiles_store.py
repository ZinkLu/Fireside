"""档案与调用记录：用例 + 仓储 + 端口实现（20-agents.md §6）。真实临时库（fireside_store.testing）。"""

from __future__ import annotations

from datetime import timedelta

import pytest
from fireside_agents import AgentHost, AgentTrace, MonologuePolicy, ToolCallRecord
from fireside_agents.application import AgentProfileService, RepoProfileSource, RepoTraceSink
from fireside_kernel.errors import DomainError, NotFound
from fireside_kernel.ids import new_agent_trace_id
from fireside_store.testing import make_env, seed


@pytest.fixture
async def env(tmp_path):
    e = await make_env(tmp_path)
    yield e
    await e.db.dispose()


def _trace(env, sd, *, days_ago: int = 0, run_id: str = "run_1", outcome: str = "ok") -> AgentTrace:
    now = env.clock.now() - timedelta(days=days_ago)
    return AgentTrace(
        id=new_agent_trace_id(),
        role="actor",
        purpose="actor_turn",
        outcome=outcome,
        started_at=now,
        ended_at=now + timedelta(seconds=2),
        channel_id=sd.channel_id,
        seat_id=sd.seat_ids["张三"],
        run_id=run_id,
        act_id=sd.act_id,
        tool_calls=(ToolCallRecord(name="recall", args={"query": "钥匙"}, result_preview="……", ms=3),),
        inner_monologues=("他在撒谎。",),
        output={"speech": "嗯。"},
        messages_json='[{"kind": "request"}]',
        requests=2,
        tokens_in=10,
        tokens_out=5,
    )


async def test_effective_profiles_defaults_then_upsert(env):
    sd = await seed(env)
    eff = await (await env.load(AgentProfileService)).effective_profiles(sd.channel_id)
    roles = sorted(p.role for p in eff)
    assert roles.count("actor") == 3 and "director" in roles and "driver" in roles
    assert not any(p.persisted for p in eff)

    seat = sd.seat_ids["张三"]
    async with env.write() as r:
        saved = await (await env.load(AgentProfileService)).upsert_profile(
            sd.channel_id,
            role="actor",
            seat_id=seat,
            worldview="凡事讲证据",
            tools=["recall"],
            monologue={"mode": "every_turn", "max_chars": 120},
        )
    assert saved.version == 1 and saved.persisted
    assert saved.monologue == MonologuePolicy(mode="every_turn", max_chars=120)
    assert saved.tools == ("recall",)

    async with env.write() as r:
        again = await (await env.load(AgentProfileService)).upsert_profile(
            sd.channel_id, role="actor", seat_id=seat, style="短句"
        )
    assert again.id == saved.id and again.version == 2
    assert again.style == "短句" and again.worldview == "凡事讲证据"  # 未给的字段保持

    got = await env.repos.agent_profiles.find(sd.channel_id, "actor", seat)
    assert got == again
    eff = await (await env.load(AgentProfileService)).effective_profiles(sd.channel_id)
    assert [p for p in eff if p.persisted] == [again]


async def test_upsert_rejects_bad_input(env):
    sd = await seed(env)
    with pytest.raises(DomainError):
        async with env.write() as r:
            await (await env.load(AgentProfileService)).upsert_profile(sd.channel_id, role="director", bogus="x")
    with pytest.raises(DomainError):
        async with env.write() as r:
            await (await env.load(AgentProfileService)).upsert_profile(
                sd.channel_id, role="actor", seat_id=sd.driver_seat_id
            )
    with pytest.raises(DomainError):  # actor 不能用作者视角工具（AC-AGT-06）
        async with env.write() as r:
            await (await env.load(AgentProfileService)).upsert_profile(
                sd.channel_id, role="actor", seat_id=sd.seat_ids["李四"], tools=["search_facts"]
            )
    with pytest.raises(NotFound):
        await (await env.load(AgentProfileService)).effective_profiles("chn_missing")
    assert await env.repos.agent_profiles.by_channel(sd.channel_id) == []


async def test_reset_profile(env):
    sd = await seed(env)
    async with env.write() as r:
        p = await (await env.load(AgentProfileService)).upsert_profile(sd.channel_id, role="narrator", style="冷峻")
    async with env.write() as r:
        back = await (await env.load(AgentProfileService)).reset_profile(sd.channel_id, p.id)
    assert not back.persisted and back.role == "narrator"
    assert await env.repos.agent_profiles.get(p.id) is None
    with pytest.raises(NotFound):
        async with env.write() as r:
            await (await env.load(AgentProfileService)).reset_profile(sd.channel_id, p.id)


async def test_template_with_removed_engine_loop_reads_tolerantly(env, caplog):
    """存量模板 loop = antigravity（已移除的引擎）：整份模板不被丢弃——模型与系统提示词照常生效，
    loop 视为跟随全局并记 warning（AC-TOOL-12）。"""
    import logging

    from fireside_agents.application import AgentTemplateService

    async with env.write() as r:
        await env.repos.settings.put(
            "agent_template:director",
            {"role": "director", "loop": "antigravity", "model": "test:default", "system_prompt": "所有角色都说短句。"},
        )
    with caplog.at_level(logging.WARNING, logger="fireside_agents.model"):
        t = await (await env.load(AgentTemplateService)).get_template("director")
    assert t.loop is None  # 跟随全局
    assert t.model == "test:default" and t.system_prompt == "所有角色都说短句。"  # 其余字段照常生效
    assert any("antigravity" in r.getMessage() for r in caplog.records)


async def test_profile_source_feeds_host(env):
    sd = await seed(env)
    seat = sd.seat_ids["李四"]
    host = AgentHost(None, profiles=await env.load(RepoProfileSource))
    assert not (await host.profile(sd.channel_id, "actor", seat)).persisted
    async with env.write() as r:
        await (await env.load(AgentProfileService)).upsert_profile(
            sd.channel_id, role="actor", seat_id=seat, worldview="谁都不信"
        )
    actor = await host.actor(sd.channel_id, seat)  # 改了立刻生效：每次构造都读一次
    assert actor.profile.persisted and actor.profile.worldview == "谁都不信"
    director = await host.director(sd.channel_id)
    assert director.profile.role == "director" and not director.profile.persisted


async def test_trace_sink_and_queries(env):
    sd = await seed(env)
    sink = await env.load(RepoTraceSink)
    t1 = _trace(env, sd, run_id="run_a")
    t2 = _trace(env, sd, run_id="run_b", outcome="failed", days_ago=10)
    await sink.record(t1)
    await sink.record(t2)

    got = await (await env.load(AgentProfileService)).get_trace(t1.id)
    assert got == t1
    assert [t.id for t in await (await env.load(AgentProfileService)).list_traces(sd.channel_id)] == [
        t1.id,
        t2.id,
    ]  # 新 → 旧
    assert [t.id for t in await (await env.load(AgentProfileService)).list_traces(sd.channel_id, run_id="run_b")] == [
        t2.id
    ]
    assert await (await env.load(AgentProfileService)).list_traces("chn_other") == []
    with pytest.raises(NotFound):
        await (await env.load(AgentProfileService)).get_trace("agt_missing")

    async with env.write() as r:
        n = await (await env.load(AgentProfileService)).prune_traces(7)
    assert n == 1
    assert [t.id for t in await (await env.load(AgentProfileService)).list_traces(sd.channel_id)] == [t1.id]
