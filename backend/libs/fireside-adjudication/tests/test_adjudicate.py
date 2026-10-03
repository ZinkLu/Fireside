"""T-ADJ-04/05/06/07/11/12/14：用例集成。"""

from __future__ import annotations

from dataclasses import replace

import pytest

import fireside_adjudication as adj
from fireside_channel.application import ChannelService
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_rehearsal.domain.model import ActRecord
from fireside_rehearsal.application import RepoCastProvider, RepoEntityProbe
from fireside_store.testing import make_env, seed
from fireside_timeline.application import TimelineService
from fireside_world.application import EntityService
from fireside_world.domain.model import ProfilePatch


@pytest.fixture
async def trpg(tmp_path):
    e = await make_env(tmp_path)
    s = await seed(e, preset="trpg")
    async with e.write() as u:
        await (await e.load(EntityService)).update_entity(
            s.entity_ids["张三"], profile=ProfilePatch(sheet={"skills": {"说服": 3}})
        )
    return e, s


async def run(e, s, request, *, act_id=None, **kw):
    async with e.write() as u:
        out = await (await e.load(adj.AdjudicationService)).adjudicate(
            await e.load(RepoCastProvider),
            await e.load(RepoEntityProbe),
            channel_id=s.channel_id,
            act_id=act_id or s.act_id,
            request=request,
            rng=kw.pop("rng", adj.SeededRng(1)),
            **kw,
        )
    return out


def req(s, **kw):
    return adj.CheckRequest(actor_seat_id=s.seat_ids["张三"], skill="说服", intent="说服守卫放行", **kw)


async def test_adjudicate_writes_process_and_result_with_channel_audience(trpg):
    e, s = trpg
    a = await run(e, s, req(s, difficulty=12))
    async with e.write() as u:
        p, r = await u.events.get(a.process_event_id), await u.events.get(a.result_event_id)
        sub = await u.sub_channels.get(p.sub_channel_id)
        assert sub.kind == "adjudication" and sub.member_seat_ids == (s.driver_seat_id,)
        assert p.audience_seat_ids == (s.driver_seat_id,)
        assert set(r.audience_seat_ids) == {*s.seat_ids.values(), s.driver_seat_id}
        assert r.sub_channel_id is None and p.seq < r.seq
        assert p.kind == "adjudication_process" and r.kind == "adjudication_result"
        assert p.author.kind == r.author.kind == "system"
        assert "+3" in p.content.text and "张三" in r.content.text
        # 角色视角看不到过程
        seen = {x.id for x in await u.events.visible(s.seat_ids["张三"], [s.act_id], None)}
        assert a.result_event_id in seen and a.process_event_id not in seen
    assert a.result.breakdown.skill_modifier == 3


async def test_same_act_reuses_sub_channel_new_act_gets_new(trpg):
    e, s = trpg
    a1 = await run(e, s, req(s))
    a2 = await run(e, s, req(s), rng=adj.SeededRng(2))
    async with e.write() as u:
        assert (await u.events.get(a1.process_event_id)).sub_channel_id == (
            await u.events.get(a2.process_event_id)
        ).sub_channel_id
        await (await e.load(TimelineService)).commit_apply(s.act_id)
        nxt = await (await e.load(TimelineService)).open_draft(s.branch_id)
        await u.act_records.save(ActRecord(act_id=nxt.id, present_seat_ids=tuple(s.seat_ids.values())))
    a3 = await run(e, s, req(s), act_id=nxt.id)
    async with e.write() as u:
        assert (await u.events.get(a3.process_event_id)).sub_channel_id != (
            await u.events.get(a1.process_event_id)
        ).sub_channel_id


async def test_screenwriter_matrix_refuses(tmp_path):
    e = await make_env(tmp_path)
    s = await seed(e)
    with pytest.raises(adj.PermissionMatrixViolation) as ei:
        await run(e, s, req(s))
    assert ei.value.code == ErrorCode.E_PERMISSION_MATRIX


async def test_custom_matrix_with_adjudication_on_works(tmp_path):
    e = await make_env(tmp_path)
    s = await seed(e)
    async with e.write() as u:
        c = await u.channels.get(s.channel_id)
        await (await e.load(ChannelService)).update_permissions(
            s.channel_id, replace(c.permissions, preset="custom", adjudication=True)
        )
    a = await run(e, s, req(s))
    assert a.result_event_id


async def test_manual_adjudicate(trpg):
    e, s = trpg
    async with e.write() as u:
        a = await (await e.load(adj.AdjudicationService)).manual_adjudicate(
            await e.load(RepoCastProvider),
            await e.load(RepoEntityProbe),
            channel_id=s.channel_id,
            act_id=s.act_id,
            actor_seat_id=s.seat_ids["李四"],
            intent="翻过围墙",
            success=False,
            note="墙太滑",
        )
    assert a.result.breakdown.engine == "manual" and a.result.roll is None and not a.result.success
    async with e.write() as u:
        p, r = await u.events.get(a.process_event_id), await u.events.get(a.result_event_id)
        assert p.content.text == "墙太滑" and p.audience_seat_ids == (s.driver_seat_id,)
        assert "李四翻过围墙" in r.content.text and "失败" in r.content.text


async def test_engine_failure_writes_nothing(trpg):
    e, s = trpg

    class Boom:
        name = "boom"

        def resolve(self, request, sheet, rng):
            raise RuntimeError("kaput")

        def skills(self, sheet):
            return []

    registry = adj.EngineRegistry([Boom()], load_entry_points=False)
    async with e.write() as u:
        with pytest.raises(adj.AdjudicationFailed):
            await (await e.load(adj.AdjudicationService)).adjudicate(
                await e.load(RepoCastProvider),
                await e.load(RepoEntityProbe),
                channel_id=s.channel_id,
                act_id=s.act_id,
                request=req(s),
                rng=adj.SeededRng(1),
                engine_name="boom",
                registry=registry,
            )
        assert await u.events.by_acts([s.act_id]) == []
        assert await u.sub_channels.by_act(s.act_id) == []


async def test_validation_errors(trpg):
    e, s = trpg
    with pytest.raises(DomainError) as ei:
        await run(e, s, req(s), engine_name="nope")
    assert ei.value.code == ErrorCode.E_VALIDATION
    with pytest.raises(DomainError) as ei:
        await run(e, s, adj.CheckRequest(actor_seat_id=s.driver_seat_id, skill="x", intent="y"))
    assert ei.value.code == ErrorCode.E_VALIDATION
    with pytest.raises(DomainError):
        await run(e, s, req(s, difficulty=500))


async def test_registered_custom_engine_participates(trpg):
    e, s = trpg

    class Coin:
        name = "coin"

        def resolve(self, request, sheet, rng):
            roll = rng.roll(2)
            return adj.CheckResult(
                roll=roll,
                total=roll,
                success=roll == 2,
                margin=roll - 2,
                breakdown=adj.Breakdown(engine="coin", dice="1d2", difficulty=2),
            )

        def skills(self, sheet):
            return []

    a = await run(
        e,
        s,
        req(s),
        engine_name="coin",
        registry=adj.EngineRegistry([Coin()], load_entry_points=False),
        reveal="numbers",
    )
    assert a.result.breakdown.engine == "coin"
