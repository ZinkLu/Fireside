"""收令者前幕历史：真实幕树、受众快照与完整渲染预算，零模型调用。"""

import re
from dataclasses import replace

import pytest
from fireside_agents.contracts import StateDigest
from fireside_channel.application import ChannelEventService
from fireside_channel.domain.model import Author, Content
from fireside_rehearsal.application.cast import RepoCastProvider
from fireside_rehearsal.application.digest import DigestService, bound_visible_history
from fireside_rehearsal.domain.model import Achievement, ActRecord, Summary
from fireside_store.testing import make_env, seed
from fireside_timeline.application import TimelineService


@pytest.fixture
async def digest_env(tmp_path, request):
    env = await make_env(tmp_path)
    seeded = await seed(env, preset=getattr(request, "param", "screenwriter"))
    try:
        yield env, seeded
    finally:
        await env.db.dispose()


async def _append(env, seeded, act_id, text, *, kind="speech", author=None, sub_id=None):
    return await (await env.load(ChannelEventService)).append_event(
        await env.load(RepoCastProvider),
        channel_id=seeded.channel_id,
        act_id=act_id,
        kind=kind,
        author=author or Author.seat(seeded.seat_ids["李四"]),
        content=Content(text=text),
        sub_channel_id=sub_id,
    )


async def _open_act(env, seeded, *, branch_id=None):
    act = await (await env.load(TimelineService)).open_draft(branch_id or seeded.branch_id)
    await env.repos.act_records.save(ActRecord(act_id=act.id, present_seat_ids=tuple(seeded.seat_ids.values())))
    return act


async def _recipient(env, seeded, act_id, *, name="张三", **limits):
    digest_service = await env.load(DigestService)
    base = await digest_service.build_digest(act_id)
    seat = next(seat for seat in await digest_service.seat_infos(seeded.channel_id) if seat.name == name)
    return base, await digest_service.recipient_digest(act_id, seat, base, **limits)


async def test_recipient_history_follows_lineage_and_original_audience(digest_env):
    env, seeded = digest_env
    z, l, zh = (seeded.seat_ids[name] for name in ("张三", "李四", "周衡"))
    timeline = await env.load(TimelineService)
    events = await env.load(ChannelEventService)
    cast = await env.load(RepoCastProvider)

    async with env.write() as repos:
        await _append(env, seeded, seeded.act_id, "ROOT-PUBLIC")
        own_private = await events.open_sub_channel(
            cast,
            channel_id=seeded.channel_id,
            act_id=seeded.act_id,
            kind="private",
            member_seat_ids=(z, l),
        )
        await _append(env, seeded, seeded.act_id, "OWN-PRIVATE", sub_id=own_private.id)
        others_private = await events.open_sub_channel(
            cast,
            channel_id=seeded.channel_id,
            act_id=seeded.act_id,
            kind="private",
            member_seat_ids=(l, zh),
        )
        await _append(env, seeded, seeded.act_id, "OTHERS-PRIVATE", sub_id=others_private.id)
        director = await events.open_sub_channel(
            cast,
            channel_id=seeded.channel_id,
            act_id=seeded.act_id,
            kind="director",
            member_seat_ids=(seeded.driver_seat_id, z),
        )
        await _append(
            env,
            seeded,
            seeded.act_id,
            "OLD-DIRECTION",
            kind="direction_note",
            author=Author.driver(),
            sub_id=director.id,
        )
        await _append(env, seeded, seeded.act_id, "OWN-INNER", kind="inner_monologue", author=Author.seat(z))
        await _append(env, seeded, seeded.act_id, "OLD-CONTROL", kind="system", author=Author.system())
        await _append(env, seeded, seeded.act_id, "OLD-DEGRADED", kind="degraded_summary", author=Author.system())
        root_record = await repos.act_records.get(seeded.act_id)
        await repos.act_records.save(
            replace(
                root_record,
                present_seat_ids=(l, zh),
                summary=Summary(achievement=(Achievement(goal="AUTHOR-SUMMARY", status="partial"),)),
            )
        )
        absent_event = await _append(env, seeded, seeded.act_id, "WHEN-Z-ABSENT")
        assert z not in absent_event.audience_seat_ids
        await timeline.commit_apply(seeded.act_id)

        side_branch = await timeline.branch_from(seeded.act_id, name="旁支")
        sibling = await _open_act(env, seeded, branch_id=side_branch.id)
        sibling_event = await _append(env, seeded, sibling.id, "SIBLING-ONLY")
        assert z in sibling_event.audience_seat_ids
        await timeline.commit_apply(sibling.id)

        ancestor = await _open_act(env, seeded)
        await _append(env, seeded, ancestor.id, "ANCESTOR-ACTION", kind="action")
        await _append(env, seeded, ancestor.id, "ANCESTOR-NARRATION", kind="narration", author=Author.driver())
        await timeline.commit_apply(ancestor.id)

        current = await _open_act(env, seeded)
        await _append(env, seeded, current.id, "CURRENT-ONLY")
        current_director = await events.open_sub_channel(
            cast,
            channel_id=seeded.channel_id,
            act_id=current.id,
            kind="director",
            member_seat_ids=(seeded.driver_seat_id, z),
        )
        await _append(
            env,
            seeded,
            current.id,
            "CURRENT-DIRECTION",
            kind="direction_note",
            author=Author.driver(),
            sub_id=current_director.id,
        )

    async with env.read():
        base, scoped = await _recipient(env, seeded, current.id)
        _, l_scoped = await _recipient(env, seeded, current.id, name="李四")
        service = await env.load(DigestService)
        z_seat = next(seat for seat in await service.seat_infos(seeded.channel_id) if seat.name == "张三")
        restored = await service.recipient_digest(
            current.id,
            z_seat,
            replace(
                scoped,
                visible_history_events=("STALE-HISTORY",),
                visible_history_omitted_events=19,
                visible_history_suppressed=True,
                director_execution_context="STALE-EXECUTION",
            ),
        )
        public = await service.public_digest(current.id, replace(base, director_execution_context="STALE-EXECUTION"))

    assert isinstance(scoped.visible_history_events, tuple)
    history = "\n".join(scoped.visible_history_events)
    expected = ("ROOT-PUBLIC", "OWN-PRIVATE", "ANCESTOR-ACTION", "ANCESTOR-NARRATION")
    assert all(token in history for token in expected)
    assert [history.index(token) for token in expected] == sorted(history.index(token) for token in expected)
    for token in (
        "OTHERS-PRIVATE",
        "WHEN-Z-ABSENT",
        "SIBLING-ONLY",
        "OWN-INNER",
        "OLD-DIRECTION",
        "OLD-CONTROL",
        "OLD-DEGRADED",
        "CURRENT-ONLY",
        "CURRENT-DIRECTION",
        "AUTHOR-SUMMARY",
    ):
        assert token not in history
    assert scoped.visible_history_omitted_events == 0
    assert scoped.visible_history_suppressed is False
    assert restored.visible_history_events == scoped.visible_history_events
    assert restored.visible_history_omitted_events == 0
    assert restored.visible_history_suppressed is False
    assert restored.director_execution_context == public.director_execution_context == ""
    assert "STALE-EXECUTION" not in restored.director_text() + public.director_text()
    assert "STALE-HISTORY" not in restored.as_text()
    assert "OWN-PRIVATE" in "\n".join(l_scoped.visible_history_events)
    assert "OTHERS-PRIVATE" in "\n".join(l_scoped.visible_history_events)
    assert "WHEN-Z-ABSENT" in "\n".join(l_scoped.visible_history_events)

    current_text = "\n".join(scoped.current_act_events)
    assert "CURRENT-ONLY" in current_text
    assert "CURRENT-DIRECTION" in current_text  # 本幕种类语义沿用，祖先白名单不影响本幕。
    assert not any(token in current_text for token in expected)
    assert scoped.recent_summaries == []
    assert "AUTHOR-SUMMARY" not in scoped.as_text()
    assert "AUTHOR-SUMMARY" in base.as_text()
    assert base.visible_history_events == ()
    assert base.visible_history_omitted_events == 0
    assert "前幕可见历史（有界窗口，原始事件）：" in scoped.history_text()
    assert scoped.history_text() in scoped.as_text()


async def test_default_history_window_retains_latest_64_events_in_chronological_order(digest_env):
    env, seeded = digest_env
    timeline = await env.load(TimelineService)
    async with env.write():
        for i in range(35):
            await _append(env, seeded, seeded.act_id, f"HISTORY-{i:03d}")
        await timeline.commit_apply(seeded.act_id)
        ancestor = await _open_act(env, seeded)
        for i in range(35, 70):
            await _append(env, seeded, ancestor.id, f"HISTORY-{i:03d}")
        # 对本人可见的控制与独白也不能占历史名额或增加省略计数。
        await _append(env, seeded, ancestor.id, "CONTROL-AT-END", kind="system", author=Author.system())
        await _append(
            env,
            seeded,
            ancestor.id,
            "INNER-AT-END",
            kind="inner_monologue",
            author=Author.seat(seeded.seat_ids["张三"]),
        )
        await timeline.commit_apply(ancestor.id)
        current = await _open_act(env, seeded)
        await _append(env, seeded, current.id, "CURRENT-EXCLUDED-FROM-HISTORY")

    async with env.read():
        _, scoped = await _recipient(env, seeded, current.id)
        _, limited = await _recipient(env, seeded, current.id, history_event_limit=3)

    assert len(scoped.visible_history_events) == 64
    assert re.findall(r"HISTORY-(\d{3})", "\n".join(scoped.visible_history_events)) == [
        f"{i:03d}" for i in range(6, 70)
    ]
    assert scoped.visible_history_omitted_events == 6
    assert len(scoped.history_text()) <= 6000
    assert "省略" in scoped.history_text()
    assert "CONTROL-AT-END" not in scoped.history_text()
    assert "INNER-AT-END" not in scoped.history_text()
    assert "CURRENT-EXCLUDED-FROM-HISTORY" not in scoped.history_text()
    assert re.findall(r"HISTORY-(\d{3})", "\n".join(limited.visible_history_events)) == ["067", "068", "069"]
    assert limited.visible_history_omitted_events == 67


async def test_character_limit_bounds_complete_rendered_history_and_omission_count(digest_env):
    env, seeded = digest_env
    timeline = await env.load(TimelineService)
    async with env.write():
        for i in range(12):
            await _append(env, seeded, seeded.act_id, f"BUDGET-{i:03d}-" + "文" * 48)
        await timeline.commit_apply(seeded.act_id)
        current = await _open_act(env, seeded)
        await _append(env, seeded, current.id, "CURRENT-LONG-" + "文" * 1000)

    async with env.read():
        _, scoped = await _recipient(env, seeded, current.id, history_char_limit=256)

    displayed = re.findall(r"BUDGET-(\d{3})", "\n".join(scoped.visible_history_events))
    assert 0 < len(displayed) < 12
    assert displayed == [f"{i:03d}" for i in range(12 - len(displayed), 12)]
    assert scoped.visible_history_omitted_events == 12 - len(displayed)
    assert len(scoped.history_text()) <= 256  # 标题、换行、序号和省略提示均算预算。
    assert "省略" in scoped.history_text()
    assert "CURRENT-LONG-" not in scoped.history_text()
    assert "CURRENT-LONG-" in "\n".join(scoped.current_act_events)


@pytest.mark.parametrize("char_limit", (128, 256))
async def test_oversized_latest_event_is_truncated_without_counting_it_as_omitted(digest_env, char_limit):
    env, seeded = digest_env
    timeline = await env.load(TimelineService)
    async with env.write():
        for i in range(3):
            await _append(env, seeded, seeded.act_id, f"OLDER-{i:03d}")
        await _append(env, seeded, seeded.act_id, "GIANT-LATEST-" + "文" * 1000)
        await timeline.commit_apply(seeded.act_id)
        current = await _open_act(env, seeded)

    async with env.read():
        _, scoped = await _recipient(env, seeded, current.id, history_char_limit=char_limit)

    assert len(scoped.visible_history_events) == 1
    assert "GIANT-LATEST-" in scoped.history_text()
    assert "本条因预算截断" in scoped.history_text()
    assert "OLDER-" not in scoped.history_text()
    assert scoped.visible_history_omitted_events == 3
    assert len(scoped.history_text()) <= char_limit


@pytest.mark.parametrize("suppressed", (False, True))
async def test_public_digest_clears_history_inherited_from_a_recipient(digest_env, suppressed):
    env, seeded = digest_env
    events = await env.load(ChannelEventService)
    cast = await env.load(RepoCastProvider)
    timeline = await env.load(TimelineService)
    z, l = (seeded.seat_ids[name] for name in ("张三", "李四"))
    async with env.write():
        private = await events.open_sub_channel(
            cast,
            channel_id=seeded.channel_id,
            act_id=seeded.act_id,
            kind="private",
            member_seat_ids=(z, l),
        )
        await _append(env, seeded, seeded.act_id, "PRIVATE-HISTORY", sub_id=private.id)
        await timeline.commit_apply(seeded.act_id)
        current = await _open_act(env, seeded)
        await _append(env, seeded, current.id, "PUBLIC-CURRENT")

    async with env.read():
        _, recipient = await _recipient(env, seeded, current.id)
        inherited = replace(recipient, visible_history_omitted_events=7, visible_history_suppressed=suppressed)
        public = await (await env.load(DigestService)).public_digest(current.id, inherited)

    assert "PRIVATE-HISTORY" in recipient.history_text()
    assert public.visible_history_events == ()
    assert public.visible_history_omitted_events == 0
    assert public.visible_history_suppressed is False
    assert public.history_text() == ""
    assert "PRIVATE-HISTORY" not in public.as_text()
    assert "PUBLIC-CURRENT" in "\n".join(public.current_act_events)
    assert public.recent_summaries == []
    assert inherited.visible_history_omitted_events == 7
    assert inherited.visible_history_suppressed is suppressed
    assert inherited.visible_history_events == recipient.visible_history_events
    if suppressed:
        assert inherited.history_text() == ""
    else:
        assert "PRIVATE-HISTORY" in inherited.history_text()


@pytest.mark.parametrize("digest_env", ["trpg"], indirect=True)
async def test_adjudication_result_survives_history_filter_but_old_ooc_does_not(digest_env):
    env, seeded = digest_env
    events = await env.load(ChannelEventService)
    cast = await env.load(RepoCastProvider)
    timeline = await env.load(TimelineService)
    z = seeded.seat_ids["张三"]
    async with env.write():
        result = await _append(
            env,
            seeded,
            seeded.act_id,
            "ADJUDICATION-RESULT",
            kind="adjudication_result",
            author=Author.system(),
        )
        assert z in result.audience_seat_ids
        ooc = await events.open_sub_channel(cast, channel_id=seeded.channel_id, act_id=seeded.act_id, kind="ooc")
        ooc_event = await _append(
            env, seeded, seeded.act_id, "OLD-OOC", kind="ooc", author=Author.seat(z), sub_id=ooc.id
        )
        assert z in ooc_event.audience_seat_ids
        await timeline.commit_apply(seeded.act_id)
        current = await _open_act(env, seeded)

    async with env.read():
        _, scoped = await _recipient(env, seeded, current.id)

    assert len(scoped.visible_history_events) == 1
    assert "ADJUDICATION-RESULT" in scoped.history_text()
    assert "OLD-OOC" not in scoped.history_text()
    assert scoped.visible_history_omitted_events == 0
    assert scoped.current_act_events == []


@pytest.mark.parametrize("token_limit", (0, 1))
def test_history_is_suppressed_when_even_omission_notice_exceeds_token_budget(token_limit):
    original = StateDigest(
        effective_facts=["KNOWN-FACT"],
        current_act_events=["CURRENT-EVENT"],
        visible_history_events=("OLD-HISTORY-0", "OLD-HISTORY-1", "OLD-HISTORY-2"),
        visible_history_omitted_events=5,
    )
    bounded = bound_visible_history(original, event_limit=2, token_limit=token_limit, count_tokens=len)

    assert bounded.visible_history_events == ()
    assert bounded.visible_history_omitted_events == 8  # 原先省略5条，窗口里的3条本次全部省略。
    assert bounded.visible_history_suppressed is True
    assert bounded.history_text() == ""
    assert len(bounded.history_text()) <= token_limit
    assert "前幕可见历史" not in bounded.as_text()
    assert "OLD-HISTORY" not in bounded.as_text()
    assert "已省略" not in bounded.as_text()
    assert "KNOWN-FACT" in bounded.as_text()
    assert "CURRENT-EVENT" in bounded.as_text()
    assert original.visible_history_omitted_events == 5
    assert original.visible_history_suppressed is False
    assert "OLD-HISTORY-2" in original.history_text()


def test_token_budget_keeps_latest_events_and_accumulates_existing_omissions():
    original = StateDigest(
        visible_history_events=tuple(f"TOKEN-HISTORY-{i:03d}-" + "文" * 16 for i in range(80)),
        visible_history_omitted_events=11,
    )
    bounded = bound_visible_history(original, token_limit=256, count_tokens=len)

    assert 0 < len(bounded.visible_history_events) < 64
    assert bounded.visible_history_suppressed is False
    assert len(bounded.history_text()) <= 256
    assert "TOKEN-HISTORY-079" in bounded.history_text()
    assert re.findall(r"TOKEN-HISTORY-(\d{3})", "\n".join(bounded.visible_history_events)) == [
        f"{i:03d}" for i in range(80 - len(bounded.visible_history_events), 80)
    ]
    assert bounded.visible_history_omitted_events == 11 + 80 - len(bounded.visible_history_events)
    assert "省略" in bounded.history_text()

    smaller = bound_visible_history(bounded, token_limit=128, count_tokens=len)
    assert smaller.visible_history_suppressed is False
    assert len(smaller.history_text()) <= 128
    assert "TOKEN-HISTORY-079" in smaller.history_text()
    assert smaller.visible_history_omitted_events == 11 + 80 - len(smaller.visible_history_events)
    assert original.visible_history_omitted_events == 11
    assert len(original.visible_history_events) == 80


def test_short_complete_history_is_not_dropped_for_a_longer_omission_notice():
    original = StateDigest(visible_history_events=("短事件",))
    exact_budget = len(original.history_text())
    bounded = bound_visible_history(original, token_limit=exact_budget, count_tokens=len)
    assert bounded.visible_history_events == original.visible_history_events
    assert bounded.visible_history_omitted_events == 0
    assert not bounded.visible_history_suppressed
    assert len(bounded.history_text()) == exact_budget
