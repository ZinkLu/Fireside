import random

import pytest
from fireside_channel.application import ChannelEventService, ChannelQueryService, ChannelService, SeatSpec
from fireside_channel.domain.model import Author, Content, Occupant
from fireside_channel.domain.permissions import PRESETS, PermissionMatrix, derive_preset, validate
from fireside_channel.domain.rules import ACTION_PHRASES, CUE_WORDS, safe_index, visible_to_all
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_rehearsal.application.cast import RepoCastProvider, RepoEntityProbe
from fireside_store.testing import make_env, seed
from fireside_timeline.application import TimelineService


async def test_matrix_validation():
    with pytest.raises(DomainError):
        validate(
            PermissionMatrix(
                preset="trpg",
                director_channel=True,
                adjudication=True,
                ooc_channel=True,
                direction_kind="obstacle",
                agent_persona_kind="player",
            )
        )
    m = PermissionMatrix(preset="custom", director_channel=True, narrator=False)
    validate(m)
    assert derive_preset(m) == "custom"
    assert derive_preset(PRESETS["trpg"]) == "trpg"
    with pytest.raises(DomainError):
        validate(PermissionMatrix(preset="custom", direction_kind="obstacle", director_channel=True))


async def test_safe_index():
    assert [safe_index(x, 8) for x in (None, -1, 99, True, 3)] == [0, 0, 0, 0, 3]


async def _setup(tmp_path):
    env = await make_env(tmp_path)
    s = await seed(env)
    return env, s


async def test_audience_and_visibility_private_and_request(tmp_path):
    env, s = await _setup(tmp_path)
    z, l, zh = s.seat_ids["张三"], s.seat_ids["李四"], s.seat_ids["周衡"]
    async with env.write() as u:
        cast = await env.load(RepoCastProvider)
        e1 = await (await env.load(ChannelEventService)).append_event(
            cast,
            channel_id=s.channel_id,
            act_id=s.act_id,
            kind="speech",
            author=Author.seat(z),
            content=Content(text="公开"),
        )
        assert set(e1.audience_seat_ids) == {z, l, zh, s.driver_seat_id}
        sub = await (await env.load(ChannelEventService)).open_sub_channel(
            cast,
            channel_id=s.channel_id,
            act_id=s.act_id,
            kind="private",
            member_seat_ids=[l, zh],
            place_hint="柜台后",
        )
        await (await env.load(ChannelEventService)).append_event(
            cast,
            channel_id=s.channel_id,
            act_id=s.act_id,
            sub_channel_id=sub.id,
            kind="speech",
            author=Author.seat(l),
            content=Content(text="SECRET-一二三四五六"),
        )
        with pytest.raises(DomainError):
            await (await env.load(ChannelEventService)).append_event(
                cast,
                channel_id=s.channel_id,
                act_id=s.act_id,
                sub_channel_id=sub.id,
                kind="speech",
                author=Author.seat(z),
                content=Content(text="非成员"),
            )
        req = await (await env.load(ChannelEventService)).request_sub_channel(
            cast,
            await env.load(RepoEntityProbe),
            channel_id=s.channel_id,
            act_id=s.act_id,
            requester_seat_id=z,
            kind="private",
            with_seat_ids=[l],
        )
        assert req.audience_seat_ids == (s.driver_seat_id,)
        sub2, summ = await (await env.load(ChannelEventService)).close_sub_channel(
            cast, await env.load(RepoEntityProbe), sub.id, action_phrase="递了张纸条"
        )
        assert summ.content.text == "〔李四与周衡在柜台后递了张纸条〕"
    async with env.read() as u:
        texts = [e.content.text for e in await (await env.load(ChannelQueryService)).visible_events(z, [s.act_id])]
        assert "SECRET-一二三四五六" not in texts and "〔李四与周衡在柜台后递了张纸条〕" in texts
        assert not any("私下说几句" in t for t in texts)
        assert "SECRET-一二三四五六" in [
            e.content.text for e in await (await env.load(ChannelQueryService)).visible_events(l, [s.act_id])
        ]
        seqs = [e.seq for e in await (await env.load(ChannelQueryService)).author_view_events([s.act_id])]
        assert seqs == list(range(1, len(seqs) + 1))
        with pytest.raises(DomainError) as ei:
            await (await env.load(ChannelQueryService)).sub_channel_detail(sub.id, as_seat=z)
        assert ei.value.code == ErrorCode.E_VISIBILITY_DENIED


async def test_shared_events_are_main_screen_events_every_seat_can_see(tmp_path):
    """公共叙事（如故事配色的素材）只取主公屏上所有席位都看得见的事件：独白、私下场次与请求都不在内。"""
    env, s = await _setup(tmp_path)
    z, l, zh = s.seat_ids["张三"], s.seat_ids["李四"], s.seat_ids["周衡"]
    async with env.write():
        cast = await env.load(RepoCastProvider)
        events = await env.load(ChannelEventService)
        common = {"channel_id": s.channel_id, "act_id": s.act_id}
        await events.append_event(
            cast, **common, kind="narration", author=Author.driver(), content=Content(text="雨落下")
        )
        await events.append_event(cast, **common, kind="speech", author=Author.seat(z), content=Content(text="公开"))
        await events.append_event(
            cast, **common, kind="inner_monologue", author=Author.seat(z), content=Content(text="INNER")
        )
        sub = await events.open_sub_channel(
            cast, **common, kind="private", member_seat_ids=[l, zh], place_hint="柜台后"
        )
        await events.append_event(
            cast, **common, sub_channel_id=sub.id, kind="speech", author=Author.seat(l), content=Content(text="PRIVATE")
        )
        await events.request_sub_channel(
            cast,
            await env.load(RepoEntityProbe),
            **common,
            requester_seat_id=z,
            kind="private",
            with_seat_ids=[l],
        )
    async with env.read():
        queries = await env.load(ChannelQueryService)
        shared = await queries.shared_events(s.channel_id, [s.act_id])
        assert [e.content.text for e in shared] == ["雨落下", "公开"]
        only_speech = await queries.shared_events(s.channel_id, [s.act_id], kinds={"speech"})
        assert [e.content.text for e in only_speech] == ["公开"]
        assert not visible_to_all(shared[0], [])  # 没有席位就没有"公共"


async def test_degraded_summary_never_leaks_text(tmp_path):
    rng = random.Random(3)
    for _ in range(5):
        env, s = await _setup(tmp_path)
        l, zh = s.seat_ids["李四"], s.seat_ids["周衡"]
        secret = "".join(rng.choice("甲乙丙丁戊己庚辛壬癸") for _ in range(8))

        class Bad:
            def classify(self, transcript, choices):
                return rng.choice([None, -1, 99, 2])

        async with env.write() as u:
            cast = await env.load(RepoCastProvider)
            sub = await (await env.load(ChannelEventService)).open_sub_channel(
                cast,
                channel_id=s.channel_id,
                act_id=s.act_id,
                kind="private",
                member_seat_ids=[l, zh],
                cue_level="observable_cue",
            )
            await (await env.load(ChannelEventService)).append_event(
                cast,
                channel_id=s.channel_id,
                act_id=s.act_id,
                sub_channel_id=sub.id,
                kind="speech",
                author=Author.seat(l),
                content=Content(text=secret),
            )
            _, summ = await (await env.load(ChannelEventService)).close_sub_channel(
                cast, await env.load(RepoEntityProbe), sub.id, classifier=Bad()
            )
            assert secret not in summ.content.text
            assert any(p in summ.content.text for p in ACTION_PHRASES) and any(
                c in summ.content.text for c in CUE_WORDS
            )


async def test_empty_private_leaves_no_trace_and_director_rules(tmp_path):
    env, s = await _setup(tmp_path)
    async with env.write() as u:
        cast = await env.load(RepoCastProvider)
        sub = await (await env.load(ChannelEventService)).open_sub_channel(
            cast,
            channel_id=s.channel_id,
            act_id=s.act_id,
            kind="private",
            member_seat_ids=[s.seat_ids["李四"], s.seat_ids["周衡"]],
        )
        _, summ = await (await env.load(ChannelEventService)).close_sub_channel(
            cast, await env.load(RepoEntityProbe), sub.id
        )
        assert summ is None
        d = await (await env.load(ChannelEventService)).open_sub_channel(
            cast, channel_id=s.channel_id, act_id=s.act_id, kind="director", member_seat_ids=[s.seat_ids["张三"]]
        )
        assert d.member_seat_ids == (s.driver_seat_id, s.seat_ids["张三"])
        with pytest.raises(DomainError) as ei:
            await (await env.load(ChannelEventService)).open_sub_channel(
                cast, channel_id=s.channel_id, act_id=s.act_id, kind="adjudication"
            )
        assert ei.value.code == ErrorCode.E_PERMISSION_MATRIX


async def test_run_rollback_reopens_subchannel_and_committed_is_immutable(tmp_path):
    env, s = await _setup(tmp_path)
    async with env.write() as u:
        cast = await env.load(RepoCastProvider)
        sub = await (await env.load(ChannelEventService)).open_sub_channel(
            cast,
            channel_id=s.channel_id,
            act_id=s.act_id,
            kind="private",
            member_seat_ids=[s.seat_ids["李四"], s.seat_ids["周衡"]],
        )
        await (await env.load(ChannelEventService)).append_event(
            cast,
            channel_id=s.channel_id,
            act_id=s.act_id,
            sub_channel_id=sub.id,
            kind="speech",
            author=Author.seat(s.seat_ids["李四"]),
            content=Content(text="x"),
        )
    async with env.write() as u:
        cast = await env.load(RepoCastProvider)
        _, summ = await (await env.load(ChannelEventService)).close_sub_channel(
            cast, await env.load(RepoEntityProbe), sub.id
        )
        await (await env.load(ChannelEventService)).truncate_draft_events(cast, s.act_id, summ.seq)
        assert (await u.sub_channels.get(sub.id)).status == "open"
        await (await env.load(ChannelEventService)).close_all_open_sub_channels(
            cast, await env.load(RepoEntityProbe), s.act_id
        )
        await (await env.load(TimelineService)).commit_apply(s.act_id)
    async with env.write() as u:
        with pytest.raises(DomainError) as ei:
            await env.sql("DELETE FROM events WHERE act_id=?", (s.act_id,))
        assert ei.value.code == ErrorCode.E_ACT_NOT_DRAFT
    async with env.write() as u:
        with pytest.raises(DomainError):
            await (await env.load(ChannelEventService)).append_event(
                await env.load(RepoCastProvider),
                channel_id=s.channel_id,
                act_id=s.act_id,
                kind="narration",
                author=Author.driver(),
                content=Content(text="late"),
            )


async def test_seats_occupant_and_delete_in_use(tmp_path):
    env, s = await _setup(tmp_path)
    async with env.write() as u:
        with pytest.raises(DomainError):
            await (await env.load(ChannelService)).change_occupant(s.driver_seat_id, Occupant(kind="vacant"))
        seat = await (await env.load(ChannelService)).change_occupant(
            s.seat_ids["张三"], Occupant(kind="human", principal_id="prn_x")
        )
        assert seat.occupant.kind == "human"
        await (await env.load(ChannelEventService)).append_event(
            await env.load(RepoCastProvider),
            channel_id=s.channel_id,
            act_id=s.act_id,
            kind="speech",
            author=Author.seat(s.seat_ids["张三"]),
            content=Content(text="我在"),
        )
        with pytest.raises(DomainError) as ei:
            await (await env.load(ChannelService)).delete_seat(s.seat_ids["张三"])
        assert ei.value.code == ErrorCode.E_SEAT_IN_USE
        with pytest.raises(DomainError):
            await (await env.load(ChannelService)).add_seat(
                await env.load(RepoEntityProbe), s.channel_id, SeatSpec(entity_id=s.entity_ids["张三"])
            )


async def test_update_permissions_blocked_by_open_director(tmp_path):
    env, s = await _setup(tmp_path)
    async with env.write() as u:
        await (await env.load(ChannelEventService)).open_sub_channel(
            await env.load(RepoCastProvider),
            channel_id=s.channel_id,
            act_id=s.act_id,
            kind="director",
            member_seat_ids=[s.seat_ids["张三"]],
        )
        with pytest.raises(DomainError) as ei:
            await (await env.load(ChannelService)).update_permissions(
                s.channel_id, PRESETS["trpg"], draft_act_ids=[s.act_id]
            )
        assert ei.value.code == ErrorCode.E_PERMISSION_MATRIX
