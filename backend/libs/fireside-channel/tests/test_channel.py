import random

import pytest
from fireside_channel.application import channels as ch
from fireside_channel.application import events as ev
from fireside_channel.application import queries as q
from fireside_channel.domain.model import Author, Content, Occupant
from fireside_channel.domain.permissions import PRESETS, PermissionMatrix, derive_preset, validate
from fireside_channel.domain.rules import ACTION_PHRASES, CUE_WORDS, safe_index
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_rehearsal.application.cast import RepoCastProvider, RepoEntityProbe
from fireside_store.testing import make_env, seed
from fireside_timeline.application import service as tl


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
        cast = RepoCastProvider(u)
        e1 = await ev.append_event(
            u,
            cast,
            channel_id=s.channel_id,
            act_id=s.act_id,
            kind="speech",
            author=Author.seat(z),
            content=Content(text="公开"),
        )
        assert set(e1.audience_seat_ids) == {z, l, zh, s.driver_seat_id}
        sub = await ev.open_sub_channel(
            u,
            cast,
            channel_id=s.channel_id,
            act_id=s.act_id,
            kind="private",
            member_seat_ids=[l, zh],
            place_hint="柜台后",
        )
        await ev.append_event(
            u,
            cast,
            channel_id=s.channel_id,
            act_id=s.act_id,
            sub_channel_id=sub.id,
            kind="speech",
            author=Author.seat(l),
            content=Content(text="SECRET-一二三四五六"),
        )
        with pytest.raises(DomainError):
            await ev.append_event(
                u,
                cast,
                channel_id=s.channel_id,
                act_id=s.act_id,
                sub_channel_id=sub.id,
                kind="speech",
                author=Author.seat(z),
                content=Content(text="非成员"),
            )
        req = await ev.request_sub_channel(
            u,
            cast,
            RepoEntityProbe(u),
            channel_id=s.channel_id,
            act_id=s.act_id,
            requester_seat_id=z,
            kind="private",
            with_seat_ids=[l],
        )
        assert req.audience_seat_ids == (s.driver_seat_id,)
        sub2, summ = await ev.close_sub_channel(u, cast, RepoEntityProbe(u), sub.id, action_phrase="递了张纸条")
        assert summ.content.text == "〔李四与周衡在柜台后递了张纸条〕"
    async with env.read() as u:
        texts = [e.content.text for e in await q.visible_events(u, z, [s.act_id])]
        assert "SECRET-一二三四五六" not in texts and "〔李四与周衡在柜台后递了张纸条〕" in texts
        assert not any("私下说几句" in t for t in texts)
        assert "SECRET-一二三四五六" in [e.content.text for e in await q.visible_events(u, l, [s.act_id])]
        seqs = [e.seq for e in await q.author_view_events(u, [s.act_id])]
        assert seqs == list(range(1, len(seqs) + 1))
        with pytest.raises(DomainError) as ei:
            await q.sub_channel_detail(u, sub.id, as_seat=z)
        assert ei.value.code == ErrorCode.E_VISIBILITY_DENIED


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
            cast = RepoCastProvider(u)
            sub = await ev.open_sub_channel(
                u,
                cast,
                channel_id=s.channel_id,
                act_id=s.act_id,
                kind="private",
                member_seat_ids=[l, zh],
                cue_level="observable_cue",
            )
            await ev.append_event(
                u,
                cast,
                channel_id=s.channel_id,
                act_id=s.act_id,
                sub_channel_id=sub.id,
                kind="speech",
                author=Author.seat(l),
                content=Content(text=secret),
            )
            _, summ = await ev.close_sub_channel(u, cast, RepoEntityProbe(u), sub.id, classifier=Bad())
            assert secret not in summ.content.text
            assert any(p in summ.content.text for p in ACTION_PHRASES) and any(
                c in summ.content.text for c in CUE_WORDS
            )


async def test_empty_private_leaves_no_trace_and_director_rules(tmp_path):
    env, s = await _setup(tmp_path)
    async with env.write() as u:
        cast = RepoCastProvider(u)
        sub = await ev.open_sub_channel(
            u,
            cast,
            channel_id=s.channel_id,
            act_id=s.act_id,
            kind="private",
            member_seat_ids=[s.seat_ids["李四"], s.seat_ids["周衡"]],
        )
        _, summ = await ev.close_sub_channel(u, cast, RepoEntityProbe(u), sub.id)
        assert summ is None
        d = await ev.open_sub_channel(
            u, cast, channel_id=s.channel_id, act_id=s.act_id, kind="director", member_seat_ids=[s.seat_ids["张三"]]
        )
        assert d.member_seat_ids == (s.driver_seat_id, s.seat_ids["张三"])
        with pytest.raises(DomainError) as ei:
            await ev.open_sub_channel(u, cast, channel_id=s.channel_id, act_id=s.act_id, kind="adjudication")
        assert ei.value.code == ErrorCode.E_PERMISSION_MATRIX


async def test_run_rollback_reopens_subchannel_and_committed_is_immutable(tmp_path):
    env, s = await _setup(tmp_path)
    async with env.write() as u:
        cast = RepoCastProvider(u)
        sub = await ev.open_sub_channel(
            u,
            cast,
            channel_id=s.channel_id,
            act_id=s.act_id,
            kind="private",
            member_seat_ids=[s.seat_ids["李四"], s.seat_ids["周衡"]],
        )
        await ev.append_event(
            u,
            cast,
            channel_id=s.channel_id,
            act_id=s.act_id,
            sub_channel_id=sub.id,
            kind="speech",
            author=Author.seat(s.seat_ids["李四"]),
            content=Content(text="x"),
        )
    async with env.write() as u:
        cast = RepoCastProvider(u)
        _, summ = await ev.close_sub_channel(u, cast, RepoEntityProbe(u), sub.id)
        await ev.truncate_draft_events(u, cast, s.act_id, summ.seq)
        assert (await u.sub_channels.get(sub.id)).status == "open"
        await ev.close_all_open_sub_channels(u, cast, RepoEntityProbe(u), s.act_id)
        await tl.commit_apply(u, s.act_id)
    async with env.write() as u:
        with pytest.raises(DomainError) as ei:
            await env.sql("DELETE FROM events WHERE act_id=?", (s.act_id,))
        assert ei.value.code == ErrorCode.E_ACT_NOT_DRAFT
    async with env.write() as u:
        with pytest.raises(DomainError):
            await ev.append_event(
                u,
                RepoCastProvider(u),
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
            await ch.change_occupant(u, s.driver_seat_id, Occupant(kind="vacant"))
        seat = await ch.change_occupant(u, s.seat_ids["张三"], Occupant(kind="human", principal_id="prn_x"))
        assert seat.occupant.kind == "human"
        await ev.append_event(
            u,
            RepoCastProvider(u),
            channel_id=s.channel_id,
            act_id=s.act_id,
            kind="speech",
            author=Author.seat(s.seat_ids["张三"]),
            content=Content(text="我在"),
        )
        with pytest.raises(DomainError) as ei:
            await ch.delete_seat(u, s.seat_ids["张三"])
        assert ei.value.code == ErrorCode.E_SEAT_IN_USE
        with pytest.raises(DomainError):
            await ch.add_seat(u, RepoEntityProbe(u), s.channel_id, ch.SeatSpec(entity_id=s.entity_ids["张三"]))


async def test_update_permissions_blocked_by_open_director(tmp_path):
    env, s = await _setup(tmp_path)
    async with env.write() as u:
        await ev.open_sub_channel(
            u,
            RepoCastProvider(u),
            channel_id=s.channel_id,
            act_id=s.act_id,
            kind="director",
            member_seat_ids=[s.seat_ids["张三"]],
        )
        with pytest.raises(DomainError) as ei:
            await ch.update_permissions(u, s.channel_id, PRESETS["trpg"], draft_act_ids=[s.act_id])
        assert ei.value.code == ErrorCode.E_PERMISSION_MATRIX
