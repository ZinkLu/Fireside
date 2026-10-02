import random

import pytest
from fireside_channel.application import channels as ch
from fireside_channel.application import events as ev
from fireside_channel.application import queries as q
from fireside_channel.domain.model import Author, Content, Occupant
from fireside_channel.domain.permissions import PRESETS, PermissionMatrix, derive_preset, validate
from fireside_channel.domain.rules import ACTION_PHRASES, CUE_WORDS, safe_index
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_rehearsal.application.cast import UowCastProvider, UowEntityProbe
from fireside_store.testing import make_env, seed
from fireside_timeline.application import service as tl


def test_matrix_validation():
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


def test_safe_index():
    assert [safe_index(x, 8) for x in (None, -1, 99, True, 3)] == [0, 0, 0, 0, 3]


def _setup():
    env = make_env()
    s = seed(env)
    return env, s


def test_audience_and_visibility_private_and_request():
    env, s = _setup()
    z, l, zh = s.seat_ids["张三"], s.seat_ids["李四"], s.seat_ids["周衡"]
    with env.uow() as u:
        cast = UowCastProvider(u)
        e1 = ev.append_event(
            u,
            cast,
            channel_id=s.channel_id,
            act_id=s.act_id,
            kind="speech",
            author=Author.seat(z),
            content=Content(text="公开"),
        )
        assert set(e1.audience_seat_ids) == {z, l, zh, s.driver_seat_id}
        sub = ev.open_sub_channel(
            u,
            cast,
            channel_id=s.channel_id,
            act_id=s.act_id,
            kind="private",
            member_seat_ids=[l, zh],
            place_hint="柜台后",
        )
        ev.append_event(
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
            ev.append_event(
                u,
                cast,
                channel_id=s.channel_id,
                act_id=s.act_id,
                sub_channel_id=sub.id,
                kind="speech",
                author=Author.seat(z),
                content=Content(text="非成员"),
            )
        req = ev.request_sub_channel(
            u,
            cast,
            UowEntityProbe(u),
            channel_id=s.channel_id,
            act_id=s.act_id,
            requester_seat_id=z,
            kind="private",
            with_seat_ids=[l],
        )
        assert req.audience_seat_ids == (s.driver_seat_id,)
        sub2, summ = ev.close_sub_channel(u, cast, UowEntityProbe(u), sub.id, action_phrase="递了张纸条")
        assert summ.content.text == "〔李四与周衡在柜台后递了张纸条〕"
        u.commit()
    with env.uow(readonly=True) as u:
        texts = [e.content.text for e in q.visible_events(u, z, [s.act_id])]
        assert "SECRET-一二三四五六" not in texts and "〔李四与周衡在柜台后递了张纸条〕" in texts
        assert not any("私下说几句" in t for t in texts)
        assert "SECRET-一二三四五六" in [e.content.text for e in q.visible_events(u, l, [s.act_id])]
        seqs = [e.seq for e in q.author_view_events(u, [s.act_id])]
        assert seqs == list(range(1, len(seqs) + 1))
        with pytest.raises(DomainError) as ei:
            q.sub_channel_detail(u, sub.id, as_seat=z)
        assert ei.value.code == ErrorCode.E_VISIBILITY_DENIED


def test_degraded_summary_never_leaks_text():
    rng = random.Random(3)
    for _ in range(5):
        env, s = _setup()
        l, zh = s.seat_ids["李四"], s.seat_ids["周衡"]
        secret = "".join(rng.choice("甲乙丙丁戊己庚辛壬癸") for _ in range(8))

        class Bad:
            def classify(self, transcript, choices):
                return rng.choice([None, -1, 99, 2])

        with env.uow() as u:
            cast = UowCastProvider(u)
            sub = ev.open_sub_channel(
                u,
                cast,
                channel_id=s.channel_id,
                act_id=s.act_id,
                kind="private",
                member_seat_ids=[l, zh],
                cue_level="observable_cue",
            )
            ev.append_event(
                u,
                cast,
                channel_id=s.channel_id,
                act_id=s.act_id,
                sub_channel_id=sub.id,
                kind="speech",
                author=Author.seat(l),
                content=Content(text=secret),
            )
            _, summ = ev.close_sub_channel(u, cast, UowEntityProbe(u), sub.id, classifier=Bad())
            assert secret not in summ.content.text
            assert any(p in summ.content.text for p in ACTION_PHRASES) and any(
                c in summ.content.text for c in CUE_WORDS
            )
            u.commit()


def test_empty_private_leaves_no_trace_and_director_rules():
    env, s = _setup()
    with env.uow() as u:
        cast = UowCastProvider(u)
        sub = ev.open_sub_channel(
            u,
            cast,
            channel_id=s.channel_id,
            act_id=s.act_id,
            kind="private",
            member_seat_ids=[s.seat_ids["李四"], s.seat_ids["周衡"]],
        )
        _, summ = ev.close_sub_channel(u, cast, UowEntityProbe(u), sub.id)
        assert summ is None
        d = ev.open_sub_channel(
            u, cast, channel_id=s.channel_id, act_id=s.act_id, kind="director", member_seat_ids=[s.seat_ids["张三"]]
        )
        assert d.member_seat_ids == (s.driver_seat_id, s.seat_ids["张三"])
        with pytest.raises(DomainError) as ei:
            ev.open_sub_channel(u, cast, channel_id=s.channel_id, act_id=s.act_id, kind="adjudication")
        assert ei.value.code == ErrorCode.E_PERMISSION_MATRIX
        u.commit()


def test_run_rollback_reopens_subchannel_and_committed_is_immutable():
    env, s = _setup()
    with env.uow() as u:
        cast = UowCastProvider(u)
        sub = ev.open_sub_channel(
            u,
            cast,
            channel_id=s.channel_id,
            act_id=s.act_id,
            kind="private",
            member_seat_ids=[s.seat_ids["李四"], s.seat_ids["周衡"]],
        )
        ev.append_event(
            u,
            cast,
            channel_id=s.channel_id,
            act_id=s.act_id,
            sub_channel_id=sub.id,
            kind="speech",
            author=Author.seat(s.seat_ids["李四"]),
            content=Content(text="x"),
        )
        u.commit()
    with env.uow() as u:
        cast = UowCastProvider(u)
        _, summ = ev.close_sub_channel(u, cast, UowEntityProbe(u), sub.id)
        ev.truncate_draft_events(u, cast, s.act_id, summ.seq)
        assert u.sub_channels.get(sub.id).status == "open"
        ev.close_all_open_sub_channels(u, cast, UowEntityProbe(u), s.act_id)
        tl.commit_apply(u, s.act_id)
        u.commit()
    with env.uow() as u:
        with pytest.raises(DomainError) as ei:
            u.execute("DELETE FROM events WHERE act_id=?", (s.act_id,))
        assert ei.value.code == ErrorCode.E_ACT_NOT_DRAFT
    with env.uow() as u:
        with pytest.raises(DomainError):
            ev.append_event(
                u,
                UowCastProvider(u),
                channel_id=s.channel_id,
                act_id=s.act_id,
                kind="narration",
                author=Author.driver(),
                content=Content(text="late"),
            )


def test_seats_occupant_and_delete_in_use():
    env, s = _setup()
    with env.uow() as u:
        with pytest.raises(DomainError):
            ch.change_occupant(u, s.driver_seat_id, Occupant(kind="vacant"))
        seat = ch.change_occupant(u, s.seat_ids["张三"], Occupant(kind="human", principal_id="prn_x"))
        assert seat.occupant.kind == "human"
        ev.append_event(
            u,
            UowCastProvider(u),
            channel_id=s.channel_id,
            act_id=s.act_id,
            kind="speech",
            author=Author.seat(s.seat_ids["张三"]),
            content=Content(text="我在"),
        )
        with pytest.raises(DomainError) as ei:
            ch.delete_seat(u, s.seat_ids["张三"])
        assert ei.value.code == ErrorCode.E_SEAT_IN_USE
        with pytest.raises(DomainError):
            ch.add_seat(u, UowEntityProbe(u), s.channel_id, ch.SeatSpec(entity_id=s.entity_ids["张三"]))
        u.commit()


def test_update_permissions_blocked_by_open_director():
    env, s = _setup()
    with env.uow() as u:
        ev.open_sub_channel(
            u,
            UowCastProvider(u),
            channel_id=s.channel_id,
            act_id=s.act_id,
            kind="director",
            member_seat_ids=[s.seat_ids["张三"]],
        )
        with pytest.raises(DomainError) as ei:
            ch.update_permissions(u, s.channel_id, PRESETS["trpg"], draft_act_ids=[s.act_id])
        assert ei.value.code == ErrorCode.E_PERMISSION_MATRIX
        u.commit()
