"""全文对照保留事件来源和幕边界，且报告对应实际演员输入；全部离线。"""

import json
from dataclasses import dataclass

import pytest
from fireside_channel.application import ChannelEventService
from fireside_channel.domain.model import Author, Content
from fireside_cli.bench import run_bench
from fireside_cli.bench_observations import ContinuousActorHarness, ContinuousHydrationHarness
from fireside_llm import CallContext, UsageQuery
from fireside_memory import Budget
from fireside_rehearsal.application import ActService
from fireside_rehearsal.application.acts import DirectionInput
from fireside_rehearsal.application.cast import RepoCastProvider
from fireside_rehearsal.domain.ports import TurnHints, TurnResult
from fireside_server import Container, load_settings
from fireside_server.composition import CompositionService
from fireside_store import transaction_scope
from fireside_timeline.application import TimelineService
from fireside_world.application import EntityService
from fireside_world.domain.model import ProfilePatch


@pytest.fixture()
async def container(tmp_path):
    c = Container(load_settings([], home=tmp_path / "home", overrides={"model": "test", "memory": {"prewarm": False}}))
    await c.start()
    try:
        yield c
    finally:
        await c.shutdown()


@dataclass(frozen=True)
class ActTranscript:
    expected_lines: tuple[str, ...]
    own_thought_line: str
    shared_text: str
    hidden_texts: tuple[str, ...]


async def _seed_act(c, ids, act_id, marker):
    characters = [s for s in await c.repos.seats.by_channel(ids.channel_id) if s.entity_id]
    actor, partner, outsider = characters[:3]
    entity = await c.repos.entities.get(actor.entity_id)
    channel = await c.repos.channels.get(ids.channel_id)
    assert entity is not None and channel is not None
    driver = await c.repos.seats.driver_seat(ids.channel_id)
    events = await c.load(ChannelEventService)
    cast = await c.load(RepoCastProvider)
    text = f"{marker}：黄铜钥匙放在桌心。"
    hidden = (f"{marker}：他人私聊暗号。", f"{marker}：他人导演指令。", f"{marker}：他人心中秘密。")

    async def append(kind, author, content, sub=None):
        return await events.append_event(
            cast,
            channel_id=ids.channel_id,
            act_id=act_id,
            kind=kind,
            author=author,
            content=Content(text=content),
            sub_channel_id=sub.id if sub else None,
        )

    async def sub_channel(kind, members):
        return await events.ensure_sub_channel(
            cast, channel_id=ids.channel_id, act_id=act_id, kind=kind, member_seat_ids=members
        )

    expected = []
    async with transaction_scope():
        for kind, label in (("speech", "台词·公开"), ("action", "动作·公开")):
            event = await append(kind, Author.seat(actor.id), text)
            expected.append(f"#{event.seq} [{label}] {entity.name}：{text}")
        own_director = await sub_channel("director", (driver.id, actor.id))
        event = await append("direction_note", Author.driver(), text, own_director)
        expected.append(f"#{event.seq} [导演指令·导演沟通] {channel.permissions.driver_label}：{text}")
        own_private = await sub_channel("private", (actor.id, partner.id))
        event = await append("speech", Author.seat(actor.id), text, own_private)
        expected.append(f"#{event.seq} [台词·私下] {entity.name}：{text}")
        thought_text = f"{marker}：我在心里记住水痕。"
        thought = await append("inner_monologue", Author.seat(actor.id), thought_text)
        thought_line = f"#{thought.seq} [内心独白·本人私下] {entity.name}：{thought_text}"

        other_private = await sub_channel("private", (partner.id, outsider.id))
        await append("speech", Author.seat(partner.id), hidden[0], other_private)
        other_director = await sub_channel("director", (driver.id, outsider.id))
        await append("direction_note", Author.driver(), hidden[1], other_director)
        await append("inner_monologue", Author.seat(partner.id), hidden[2])
    return actor.id, ActTranscript(tuple(expected), thought_line, text, hidden)


async def test_full_transcript_keeps_act_boundaries_semantics_visibility_and_upto(container):
    c = container
    ids, _ = await (await c.load(CompositionService)).install_sample("gray-harbor", fresh=True)
    actor_id, first = await _seed_act(c, ids, ids.act_id, "FIRST-ACT")
    seats = [s.id for s in await c.repos.seats.by_channel(ids.channel_id) if s.entity_id]
    async with transaction_scope():
        await (await c.load(TimelineService)).commit_apply(ids.act_id)
        second_act, _ = await (await c.load(ActService)).open_act(
            branch_id=ids.branch_id,
            direction=DirectionInput(text="承接桌上的钥匙。"),
            present_seat_ids=seats,
        )
    _, second = await _seed_act(c, ids, second_act.id, "SECOND-ACT")
    harness = await c.load(ContinuousHydrationHarness)
    budget = Budget(model_id="test:default", context_window=200, reserve_for_output=0)

    full = await harness.hydrate(actor_id, second_act.id, None, budget, None)
    text = full.as_text()
    first_header = "【第一幕·完整可见原文】"
    second_header = "【第二幕·完整可见原文】"
    assert text.index(first_header) < text.index(second_header)
    first_block, second_block = text.split(first_header, 1)[1].split(second_header, 1)
    for block, expected in ((first_block, first), (second_block, second)):
        assert [line for line in block.splitlines() if expected.shared_text in line] == list(expected.expected_lines)
        assert expected.own_thought_line in block
        assert expected.expected_lines[0].startswith("#1 "), "同一seq在不同幕须能保留各自出处"
        assert all(secret not in text for secret in expected.hidden_texts)
    assert "【本幕】" not in text and "[内心独白·公开]" not in text
    counted = c.gateway.estimate_tokens(text, budget.model_id)
    assert full.meta.tokens_total == full.meta.tokens_by_block["continuous_context"] == counted
    assert full.meta.truncated == () and full.meta.llm_calls == 0

    before_current = await harness.hydrate(actor_id, second_act.id, 0, budget, None)
    assert first.shared_text in before_current.as_text()
    assert second.shared_text not in before_current.as_text()
    assert second.own_thought_line not in before_current.as_text()
    through_first_event = await harness.hydrate(actor_id, second_act.id, 1, budget, None)
    assert second.expected_lines[0] in through_first_event.as_text()
    assert all(line not in through_first_event.as_text() for line in second.expected_lines[1:])
    for context in (before_current, through_first_event):
        assert context.meta.tokens_total == c.gateway.estimate_tokens(context.as_text(), budget.model_id)
    assert await c.repos.usage.list(UsageQuery()) == []


async def test_bench_b_observations_match_the_final_actor_input(container, tmp_path, monkeypatch):
    c = container
    executor = await c.run_executor()
    actor_type = type(executor.actor)
    take_turn = actor_type.take_turn
    received = []

    async def capture(self, context, seat, hints, attribution):
        received.append(
            {
                "channel_id": attribution.channel_id,
                "act_id": context.act_id,
                "seat_id": seat.seat_id,
                "text": context.as_text(),
                "tokens": context.meta.tokens_total,
                "model": context.meta.model_id,
            }
        )
        return await take_turn(self, context, seat, hints, attribution)

    monkeypatch.setattr(actor_type, "take_turn", capture)
    report = await run_bench(
        c,
        mode="hydration-fidelity",
        sample="gray-harbor",
        acts=2,
        fork_at=0,
        budget_usd_micros=5_000_000,
        out_dir=tmp_path / "reports",
        confirm=True,
    )
    assert report["truncated"] is False and report["meta"]["offline"] is True
    b_channel = report["artifacts"]["channel_ids"][1]
    b_inputs = [row for row in received if row["channel_id"] == b_channel]
    b_turns = [row for row in report["raw"]["turns"] if row["channel_id"] == b_channel]
    assert len(b_inputs) == len(b_turns) == 16
    for actual, observed in zip(b_inputs, b_turns, strict=True):
        assert (actual["act_id"], actual["seat_id"]) == (observed["act_id"], observed["seat_id"])
        assert actual["text"] == observed["context_text"]
        counted = c.gateway.estimate_tokens(actual["text"], actual["model"])
        assert actual["tokens"] == observed["hydration_tokens"] == observed["prompt_tokens_estimate"] == counted
        assert "[导演指令·导演沟通] 导演：" in actual["text"]
        assert "[导演指令·私下]" not in actual["text"]
        assert "[内心独白·公开]" not in actual["text"]
    assert "【第一幕·完整可见原文】" in b_inputs[-1]["text"]
    assert "【第二幕·完整可见原文】" in b_inputs[-1]["text"]
    assert "[内心独白·本人私下]" in b_inputs[-1]["text"]

    traces = [
        trace
        for trace in await c.repos.agent_traces.list(channel_id=b_channel, limit=100)
        if trace.purpose == "actor_turn"
    ]
    traces.sort(key=lambda trace: (trace.started_at, trace.id))
    assert len(traces) == len(b_inputs)
    for trace, actual in zip(traces, b_inputs, strict=True):
        assert (trace.act_id, trace.seat_id) == (actual["act_id"], actual["seat_id"])
        initial_prompts = []
        for message in json.loads(trace.messages_json):
            if message["kind"] == "response":
                break
            initial_prompts.extend(part["content"] for part in message["parts"] if part["part_kind"] == "user-prompt")
        assert len(initial_prompts) == 1
        assert initial_prompts[0].startswith(actual["text"] + "\n\n")


async def test_continuous_actor_freezes_initial_profile_and_recounts_final_context(container):
    c = container
    ids, _ = await (await c.load(CompositionService)).install_sample("gray-harbor", fresh=True)
    actor_id, _ = await _seed_act(c, ids, ids.act_id, "PROFILE-BASELINE")
    executor = await c.run_executor()
    seat = next(info for info in await executor.digest_service.seat_infos(ids.channel_id) if info.seat_id == actor_id)
    harness = await c.load(ContinuousHydrationHarness)
    budget = Budget(model_id="test:default", context_window=200, reserve_for_output=0)
    initial = await harness.hydrate(actor_id, ids.act_id, None, budget, None)
    received = []

    class CapturingActor:
        async def take_turn(self, context, seat, hints, attribution):
            received.append(context)
            return TurnResult(action="留在原位。")

    continuous = ContinuousActorHarness(actor=CapturingActor(), container=c)
    attribution = CallContext(channel_id=ids.channel_id, act_id=ids.act_id, seat_id=actor_id)
    await continuous.take_turn(initial, seat, TurnHints(), attribution)
    profile_marker = "CHANGED-PROFILE-" * 100
    new_event = "PROFILE-FRESH-EVENT：用手指点了点桌沿。"
    async with transaction_scope():
        await (await c.load(EntityService)).update_entity(seat.entity_id, profile=ProfilePatch(persona=profile_marker))
        await (await c.load(ChannelEventService)).append_event(
            await c.load(RepoCastProvider),
            channel_id=ids.channel_id,
            act_id=ids.act_id,
            kind="action",
            author=Author.seat(actor_id),
            content=Content(text=new_event),
        )
    changed = await harness.hydrate(actor_id, ids.act_id, None, budget, None)
    assert profile_marker in changed.as_text()
    await continuous.take_turn(changed, seat, TurnHints(), attribution)
    final = received[-1]
    assert final.profile_block == initial.profile_block
    assert profile_marker not in final.as_text() and new_event in final.as_text()
    counted = c.gateway.estimate_tokens(final.as_text(), budget.model_id)
    assert final.meta.tokens_total == final.meta.tokens_by_block["continuous_context"] == counted
    assert final.meta.tokens_total < changed.meta.tokens_total
    assert continuous.turns[-1].context_text == final.as_text()
    assert continuous.turns[-1].hydration_tokens == continuous.turns[-1].prompt_tokens_estimate == counted
    assert await c.repos.usage.list(UsageQuery()) == []
