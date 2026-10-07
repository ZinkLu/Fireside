"""角色召回：真实 SQLite 受众、血统与截止序号；姓名只索引已可见事件的作者。"""

import pytest
from fireside_agents.tools import build_tools
from fireside_channel.application import ChannelEventService, ChannelQueryService
from fireside_channel.domain.model import Author, Content
from fireside_rehearsal.application.cast import RepoCastProvider
from fireside_rehearsal.application.digest import DigestService
from fireside_rehearsal.application.lenses import RepoSeatLens
from fireside_rehearsal.domain.model import ActRecord
from fireside_store.testing import make_env, seed
from fireside_timeline.application import TimelineService
from fireside_world.application import WorldQueryService


@pytest.fixture
async def recall_env(tmp_path):
    env = await make_env(tmp_path)
    seeded = await seed(env)
    try:
        yield env, seeded
    finally:
        await env.db.dispose()


async def _lens(env, seeded, act_id, *, upto_seq=None):
    return RepoSeatLens(
        acts=env.repos.acts,
        entities=env.repos.entities,
        channel_queries=await env.load(ChannelQueryService),
        world_queries=await env.load(WorldQueryService),
        digests=await env.load(DigestService),
        seat_id=seeded.seat_ids["张三"],
        entity_id=seeded.entity_ids["张三"],
        name="张三",
        channel_id=seeded.channel_id,
        world_id=seeded.world_id,
        act_id=act_id,
        upto_seq=upto_seq,
    )


async def _append(env, seeded, act_id, text, *, kind="speech", author_name="周衡", sub_id=None):
    return await (await env.load(ChannelEventService)).append_event(
        await env.load(RepoCastProvider),
        channel_id=seeded.channel_id,
        act_id=act_id,
        kind=kind,
        author=Author.seat(seeded.seat_ids[author_name]),
        content=Content(text=text),
        sub_channel_id=sub_id,
    )


async def _open_act(env, seeded, branch_id):
    act = await (await env.load(TimelineService)).open_draft(branch_id)
    await env.repos.act_records.save(ActRecord(act_id=act.id, present_seat_ids=tuple(seeded.seat_ids.values())))
    return act


@pytest.mark.parametrize("query", ["周衡", "周衡说过的行踪"])
async def test_recall_finds_speaker_without_name_in_first_person_speech(recall_env, query):
    env, seeded = recall_env
    original = "我当时在北门清点木箱，没人能给我作证。"
    async with env.write():
        event = await _append(env, seeded, seeded.act_id, original)
    async with env.read():
        lens = await _lens(env, seeded, seeded.act_id)
        before = await env.repos.facts.by_world(seeded.world_id)
        assert await lens.recall(query) == [f"[第一幕] 周衡：「{original}」"]
        assert await lens.recall("北门清点") == [f"[第一幕] 周衡：「{original}」"]
        # 台词作为原始台词返回，不新增设定，也不把自称变成已核实的世界事实。
        assert await env.repos.facts.by_world(seeded.world_id) == before
        assert all(original not in line for line in await lens.known_about("周衡"))
        assert (await env.repos.events.get(event.id)).content.text == original


@pytest.mark.parametrize("query", ["周衡", "木箱"])
async def test_recall_name_and_text_respect_audience_lineage_and_turn_cutoff(recall_env, query):
    env, seeded = recall_env
    z, l, zh = (seeded.seat_ids[name] for name in ("张三", "李四", "周衡"))
    timeline = await env.load(TimelineService)
    events = await env.load(ChannelEventService)
    cast = await env.load(RepoCastProvider)
    async with env.write():
        public = await _append(env, seeded, seeded.act_id, "木箱已经清点。")
        private = await events.open_sub_channel(
            cast,
            channel_id=seeded.channel_id,
            act_id=seeded.act_id,
            kind="private",
            member_seat_ids=(z, zh),
        )
        own_private = await _append(env, seeded, seeded.act_id, "木箱的暗格还没打开。", sub_id=private.id)
        hidden = await events.open_sub_channel(
            cast,
            channel_id=seeded.channel_id,
            act_id=seeded.act_id,
            kind="private",
            member_seat_ids=(l, zh),
        )
        hidden_event = await _append(env, seeded, seeded.act_id, "木箱藏在密室。", sub_id=hidden.id)
        inner = await _append(
            env, seeded, seeded.act_id, "周衡或许骗我，木箱未必在这里。", kind="inner_monologue", author_name="张三"
        )
        assert z in public.audience_seat_ids and z in own_private.audience_seat_ids
        assert z not in hidden_event.audience_seat_ids and z in inner.audience_seat_ids
        await timeline.commit_apply(seeded.act_id)
        branch = await timeline.branch_from(seeded.act_id, name="旁支")
        sibling = await _open_act(env, seeded, branch.id)
        sibling_event = await _append(env, seeded, sibling.id, "木箱在另一条支线被卖掉了。")
        assert z in sibling_event.audience_seat_ids
        await timeline.commit_apply(sibling.id)
        current = await _open_act(env, seeded, seeded.branch_id)
        before_cutoff = await _append(env, seeded, current.id, "木箱暂时留下。")
        after_cutoff = await _append(env, seeded, current.id, "木箱后来被运走。")
        assert z in after_cutoff.audience_seat_ids

    expected = [
        "[第一幕] 周衡：「木箱已经清点。」",
        "[第一幕] （私下·private）周衡：「木箱的暗格还没打开。」",
        "[第二幕] 周衡：「木箱暂时留下。」",
    ]
    async with env.read():
        lens = await _lens(env, seeded, current.id, upto_seq=before_cutoff.seq)
        assert await lens.recall(query) == expected
        # 同分仍取较早两条，返回保持时间顺序；空查询仍取最后两条。
        assert await lens.recall(query, limit=2) == expected[:2]
        assert await lens.recall("", limit=2) == expected[-2:]
        # 展示元数据不进入词法检索，防止幕号或范围标签造出无关匹配。
        assert await lens.recall("第一幕") == []
        assert await lens.recall("私下") == []
        assert await lens.recall("private") == []


def test_recall_tool_describes_visibility_without_assuming_physical_presence():
    description = build_tools(("recall",))[0].description
    assert "你可见的历史片段" in description
    assert "台词" in description and "事实" in description
    assert "在场" not in description and "亲历" not in description
