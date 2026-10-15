"""导演规划只含实际主场行动席位；私聊计划和执行元信息不进角色上下文。"""

from dataclasses import replace

import pytest
from fireside_agents.contracts import StateDigest
from fireside_channel.application import ChannelEventService
from fireside_channel.domain.model import Occupant
from fireside_kernel.errors import ValidationError
from fireside_kernel.ids import SeatId
from fireside_llm import UsageQuery
from fireside_rehearsal.application.cast import RepoCastProvider
from fireside_rehearsal.application.runs import RunExecutor, RunService
from fireside_rehearsal.domain.model import ActPlan, Phase, PlanOptions
from fireside_store.testing import seed

from .test_rehearsal import DIRECTION_SENTINEL, _env

EXECUTION_MARKER = "导演执行范围"


class CapturingDirector:
    def __init__(self):
        self.calls: list[tuple[SeatId, StateDigest]] = []

    async def instruct(self, direction, digest, seat, attribution, *, on_draft=None):
        self.calls.append((seat.seat_id, digest))
        return f"DIR-{seat.seat_id}"

    async def pick_next(self, digest, candidates, attribution):
        return candidates[0].seat_id


@pytest.fixture
async def execution_env(tmp_path):
    env, seeded, agents = await _env(tmp_path)
    executor = await env.load(RunExecutor)
    director = CapturingDirector()
    executor.director = director
    try:
        yield env, seeded, agents, executor, director
    finally:
        await env.db.dispose()


async def _private(env, seeded, members):
    return await (await env.load(ChannelEventService)).open_sub_channel(
        await env.load(RepoCastProvider),
        channel_id=seeded.channel_id,
        act_id=seeded.act_id,
        kind="private",
        member_seat_ids=members,
    )


async def test_director_uses_public_schedule_and_current_round_without_cross_recipient_leaks(execution_env):
    env, seeded, agents, executor, director = execution_env
    z, l, zh = (seeded.seat_ids[name] for name in ("张三", "李四", "周衡"))
    async with env.write():
        private = await _private(env, seeded, (l, zh))
        plan = ActPlan(
            phases=(
                Phase(scope=private.id, rounds=1, seat_order=(l, zh)),
                Phase(scope="main", rounds=2, seat_order=(z,)),
                Phase(scope=private.id, rounds=1, seat_order=(l, zh)),
                Phase(scope="main", rounds=2, seat_order=(l,)),
            ),
            options=PlanOptions(director_every_round=True, open_with_narration=False),
        )
        run = await (await env.load(RunService)).start_run(seeded.act_id, plan=plan)

    done = await executor.execute(run.id)
    assert done.status == "succeeded", done.error
    assert [sid for sid, _ in director.calls] == [z, l, z, l]
    assert agents.actor.calls == 8
    assert not agents.narrator.digests

    for sid, digest in director.calls:
        context = digest.director_execution_context
        assert context and EXECUTION_MARKER in digest.director_text()
        assert EXECUTION_MARKER not in digest.as_text()
        assert private.id not in context and "周衡" not in context
        assert "私下" not in context
        assert "幕中不会自动插入旁白或NPC回合" in context
        assert "周衡是签字人之一" not in digest.as_text()
        name = "张三" if sid == z else "李四"
        assert f"只给{name}自身可执行的意图" in context

    for _, digest in director.calls[:2]:
        context = digest.director_execution_context
        assert "幕前" in context and "各主场阶段" in context
        assert "张三（自动角色回合）" in context and "李四（自动角色回合）" in context
    assert director.calls[0][1].director_execution_context != director.calls[1][1].director_execution_context
    z_round = director.calls[2][1].director_execution_context
    l_round = director.calls[3][1].director_execution_context
    assert "当前主场第2轮开始前" in z_round and "当前主场第2轮开始前" in l_round
    assert "张三（自动角色回合）" in z_round and "李四" not in z_round
    assert "李四（自动角色回合）" in l_round and "张三" not in l_round

    for sid, contexts in agents.actor.contexts.items():
        for text in contexts:
            assert EXECUTION_MARKER not in text
            assert "主场可行动席位" not in text
            assert DIRECTION_SENTINEL not in text
            for other in seeded.seat_ids.values():
                if other != sid:
                    assert f"DIR-{other}" not in text
    assert all(f"DIR-{z}" in text for text in agents.actor.contexts[z])
    assert f"DIR-{l}" in agents.actor.contexts[l][-1]
    assert all("DIR-" not in text for text in agents.actor.contexts[zh])
    async with env.read() as repos:
        notes = [event for event in await repos.events.by_acts([seeded.act_id]) if event.kind == "direction_note"]
    assert len(notes) == 4
    for note in notes:
        sid = next(sid for sid in (z, l) if note.content.text == f"DIR-{sid}")
        assert set(note.audience_seat_ids) == {seeded.driver_seat_id, sid}
        assert note.run_id == run.id


async def test_director_filters_unscheduled_vacant_missing_and_duplicate_seats(execution_env):
    env, seeded, _, executor, director = execution_env
    z, l, zh = (seeded.seat_ids[name] for name in ("张三", "李四", "周衡"))
    missing = SeatId("seat-missing")
    async with env.write() as repos:
        seat = await repos.seats.get(zh)
        await repos.seats.save(replace(seat, occupant=Occupant(kind="vacant")))
        plan = ActPlan(phases=(Phase(scope="main", rounds=1, seat_order=(z, zh, z, missing)),))
        run = await (await env.load(RunService)).start_run(seeded.act_id, plan=plan)
    loaded = await executor._load(run)
    base = await executor.digest_service.build_digest(seeded.act_id)
    # 保留旧的四个位置参数调用；重复或无效候选不能引入额外收令者。
    await executor._direct(run, loaded, base, (z, z, l, zh, seeded.driver_seat_id, missing))
    assert [sid for sid, _ in director.calls] == [z]
    context = director.calls[0][1].director_execution_context
    assert "张三（自动角色回合）" in context
    assert "李四" not in context and "周衡" not in context
    assert str(seeded.driver_seat_id) not in context and str(missing) not in context


@pytest.mark.parametrize("invalid_reason", ("absent", "driver", "other_channel"))
async def test_main_plan_rejects_unauthorized_scheduled_seat_before_creating_run(execution_env, invalid_reason):
    env, seeded, agents, executor, director = execution_env
    z, l, zh = (seeded.seat_ids[name] for name in ("张三", "李四", "周衡"))
    target = zh
    if invalid_reason == "other_channel":
        other = await seed(env)
        target = other.seat_ids["张三"]
    elif invalid_reason == "driver":
        target = seeded.driver_seat_id
    async with env.write() as repos:
        record = await repos.act_records.get(seeded.act_id)
        if invalid_reason == "absent":
            record = replace(record, present_seat_ids=(z, l))
            await repos.act_records.save(record)
        before_runs = await repos.runs.for_act(seeded.act_id)
        with pytest.raises(ValidationError, match="主场计划的行动席位必须是本幕在场的角色"):
            await (await env.load(RunService)).start_run(
                seeded.act_id, plan=ActPlan(phases=(Phase(scope="main", rounds=1, seat_order=(z, target)),))
            )
        assert await repos.runs.for_act(seeded.act_id) == before_runs
        assert await repos.act_records.get(seeded.act_id) == record
        assert not await repos.usage.list(UsageQuery())
    assert agents.actor.calls == 0 and director.calls == []
    assert not agents.narrator.digests


async def test_summary_only_ignores_invalid_performance_plan(execution_env):
    env, seeded, agents, executor, director = execution_env
    async with env.write():
        run = await (await env.load(RunService)).start_run(
            seeded.act_id,
            summary_only=True,
            plan=ActPlan(phases=(Phase(scope="main", rounds=1, seat_order=(seeded.driver_seat_id,)),)),
        )
    assert run.plan.phases == ()
    done = await executor.execute(run.id)
    assert done.status == "succeeded", done.error
    assert agents.actor.calls == 0 and director.calls == []


async def test_actual_plan_selects_recipients_even_with_legacy_present_subset(execution_env):
    env, seeded, _, executor, director = execution_env
    z, l = (seeded.seat_ids[name] for name in ("张三", "李四"))
    async with env.write():
        run = await (await env.load(RunService)).start_run(
            seeded.act_id, plan=ActPlan(phases=(Phase(scope="main", rounds=1, seat_order=(z, l)),))
        )
    loaded = await executor._load(run)
    digest = await executor.digest_service.build_digest(seeded.act_id)
    await executor._direct(run, loaded, digest, (z,))
    assert [sid for sid, _ in director.calls] == [z, l]


@pytest.mark.parametrize("direct_human", (False, True))
async def test_direct_human_option_controls_recipients_but_human_turn_remains_scheduled(execution_env, direct_human):
    env, seeded, _, executor, director = execution_env
    z, l, zh = (seeded.seat_ids[name] for name in ("张三", "李四", "周衡"))
    async with env.write() as repos:
        seat = await repos.seats.get(l)
        await repos.seats.save(replace(seat, occupant=Occupant(kind="human")))
        run = await (await env.load(RunService)).start_run(
            seeded.act_id,
            plan=ActPlan(
                phases=(Phase(scope="main", rounds=1, seat_order=(z, l)),),
                options=PlanOptions(direct_human_seats=direct_human),
            ),
        )
    loaded = await executor._load(run)
    base = await executor.digest_service.build_digest(seeded.act_id)
    await executor._direct(run, loaded, base, (z, l, zh))
    assert [sid for sid, _ in director.calls] == ([z, l] if direct_human else [z])
    for _, digest in director.calls:
        context = digest.director_execution_context
        assert "张三（自动角色回合）" in context
        assert "李四（等待人类操作）" in context
        assert "人类席位的回应需要人类操作" in context
        assert "周衡" not in context


async def test_private_only_run_never_calls_director(execution_env):
    env, seeded, agents, executor, director = execution_env
    l, zh = (seeded.seat_ids[name] for name in ("李四", "周衡"))
    async with env.write():
        private = await _private(env, seeded, (l, zh))
        run = await (await env.load(RunService)).start_run(
            seeded.act_id,
            plan=ActPlan(
                phases=(Phase(scope=private.id, rounds=2, seat_order=(l, zh)),),
                options=PlanOptions(director_every_round=True),
            ),
        )
    done = await executor.execute(run.id)
    assert done.status == "succeeded", done.error
    assert director.calls == []
    assert agents.actor.calls == 4
    assert not agents.narrator.digests
    for contexts in agents.actor.contexts.values():
        assert all(EXECUTION_MARKER not in text and DIRECTION_SENTINEL not in text for text in contexts)
    async with env.read() as repos:
        assert not [event for event in await repos.events.by_acts([seeded.act_id]) if event.kind == "direction_note"]


async def test_empty_main_schedule_does_not_direct_present_but_unscheduled_seats(execution_env):
    env, seeded, agents, executor, director = execution_env
    async with env.write():
        run = await (await env.load(RunService)).start_run(
            seeded.act_id, plan=ActPlan(phases=(Phase(scope="main", rounds=1, seat_order=()),))
        )
    done = await executor.execute(run.id)
    assert done.status == "succeeded", done.error
    assert director.calls == [] and agents.actor.calls == 0
