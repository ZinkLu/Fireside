"""Preserve source semantics through raw context, memory rendering, budgeting and cache keys."""

from dataclasses import replace

import pytest
from fireside_memory import Budget, DistillKey, EventView, Segment, fill_budget
from fireside_memory.domain.context import HydratedContext, ProfileBlock
from fireside_memory.application.llm_adapters import GatewayCompactor, GatewayDistiller, GatewayMonologuer
from fireside_memory.config import MemoryConfig


def event(**changes):
    base = EventView(id="evt_1", act_id="act_1", seq=1, kind="speech", speaker="张三", text="把钥匙放在桌上。")
    return replace(base, **changes)


@pytest.mark.parametrize(
    "kind,label",
    [
        ("speech", "台词"),
        ("action", "动作"),
        ("direction_note", "导演指令"),
        ("narration", "旁白"),
        ("adjudication_result", "裁定"),
        ("inner_monologue", "内心独白"),
    ],
)
def test_same_text_preserves_whether_it_is_speech_action_or_instruction(kind, label):
    source = event(kind=kind)
    assert f"[{label}·公开]" in source.line()
    assert source.line().endswith(f"张三：{source.text}")
    assert source.line() != event(kind="other").line()


@pytest.mark.parametrize(
    "scope,label",
    [("private", "私下"), ("director", "导演沟通"), ("adjudication", "裁定沟通"), ("ooc", "桌外沟通"), (None, "私下")],
)
def test_non_public_context_is_not_rendered_as_public(scope, label):
    source = event(sub_channel_id="sub_1", sub_channel_kind=scope)
    assert f"[台词·{label}]" in source.line() and "公开" not in source.line()


def test_transcript_preserves_order_and_original_text_with_kind_and_scope():
    text = "先别动。\n纸上写着[动作·公开]，这是引文。"
    instruction = event(
        kind="direction_note", text=text, speaker=None, sub_channel_id="sub_1", sub_channel_kind="director"
    )
    action = event(id="evt_2", seq=2, kind="action")
    context = HydratedContext(
        seat_id="seat_1",
        entity_id="ent_1",
        act_id="act_1",
        upto_seq=2,
        profile_block=ProfileBlock(entity_id="ent_1", name="张三"),
        recent_raw_events=(instruction, action),
    )
    rendered = context.as_text()
    assert rendered.endswith("【本幕】\n" + instruction.line() + "\n" + action.line())
    assert rendered.index(instruction.line()) < rendered.index(action.line())
    assert instruction.text == text and text in rendered
    segment = Segment(act_id="act_1", sub_channel_id=None, events=(action,))
    assert segment.transcript() == action.line()


@pytest.mark.parametrize("draft", [False, True])
@pytest.mark.parametrize(
    "changes",
    [{"kind": "action"}, {"kind": "direction_note"}, {"speaker": "李四"}, {"sub_channel_kind": "director"}],
)
def test_semantic_changes_cannot_hit_previous_distill_cache(draft, changes):
    source = event(sub_channel_id="sub_1", sub_channel_kind="private")
    old = Segment(act_id="act_1", sub_channel_id="sub_1", kind="private", events=(source,))
    new = replace(old, events=(replace(source, **changes),))
    key = lambda s: DistillKey.for_segment(s, model_id="test", prompt_version="v1", act_is_draft=draft).to_str()
    assert key(old) != key(new)
    assert key(old) == key(replace(old))


@pytest.mark.parametrize("changes", [{"kind": "director"}, {"place_hint": "偏门"}])
def test_distiller_scope_and_place_also_change_the_cache_key(changes):
    segment = Segment(act_id="act_1", sub_channel_id=None, events=(event(),))
    assert segment.content_hash() != replace(segment, **changes).content_hash()


async def test_rendered_metadata_is_in_current_event_budget():
    recent = [event(), event(id="evt_2", seq=2, kind="action")]
    result = await fill_budget(
        profile_text="",
        facts=[],
        own_fact_ids=frozenset(),
        beliefs=[],
        recent=recent,
        blocks=[],
        budget=Budget(model_id="test", context_window=10000, reserve_for_output=0),
        count=len,
        compact=None,
    )
    assert result.tokens_by_block["recent_raw_events"] == sum(len(e.line()) for e in recent)
    assert result.tokens_by_block["recent_raw_events"] > sum(len(e.text) for e in recent)


def test_new_memory_instructions_do_not_reuse_the_user_selected_old_prompt_version():
    config = MemoryConfig(prompt_version="custom-revision")
    ports = [port(None, config) for port in (GatewayDistiller, GatewayMonologuer, GatewayCompactor)]
    assert all(port.prompt_version != config.prompt_version for port in ports)
    assert all(config.prompt_version in port.prompt_version for port in ports)
    assert (
        ports[0].prompt_version
        == "custom-revision:event-semantics-v2:complete-text-v1:sentence-end-v1:distill-budget-v1:max600"
    )
    assert [port.prompt_version for port in ports[1:]] == [
        "custom-revision:event-semantics-v2:complete-text-v1:sentence-end-v1:monologue-budget-v1:max600",
        "custom-revision:event-semantics-v2:complete-text-v1:sentence-end-v1:compact-budget-v1:max800",
    ]


async def test_hydration_refreshes_old_prompt_cache_once_then_shares_it(story_factory, helpers):
    from types import SimpleNamespace

    from fireside_memory.application.llm_adapters import GatewayTokenCounter

    story = await story_factory(["张三", "李四"])
    first = await story.open_act()
    await story.say(first, "张三", "把钥匙放在桌心。", kind="action")
    await story.commit(first)
    current = await story.open_act()
    config = MemoryConfig(prompt_version="custom-revision")

    class Gateway:
        def __init__(self):
            self.legacy = True
            self.calls = []

        def resolve_model(self, purpose, ctx):
            return SimpleNamespace(id=f"offline:{purpose}")

        def estimate_tokens(self, text, model_id=None):
            return len(text)

        async def call(self, purpose, messages, **kwargs):
            self.calls.append((purpose, messages))
            return ("旧语义缓存。" if self.legacy else messages[-1].content), None

    gateway = Gateway()

    async def service(*, legacy):
        ports = [port(gateway, config) for port in (GatewayDistiller, GatewayMonologuer, GatewayCompactor)]
        if legacy:
            for port in ports:
                port.prompt_version = config.prompt_version  # Simulate already populated pre-upgrade cache keys.
        return await helpers.build_service(
            story.env,
            config=config,
            distiller=ports[0],
            monologuer=ports[1],
            compactor=ports[2],
            token_counter=GatewayTokenCounter(gateway),
        )

    budget = Budget(model_id="offline", context_window=100000)
    old = await (await service(legacy=True)).hydrate(story.seats["张三"], current, None, budget, None)
    assert "旧语义缓存" in old.as_text() and len(gateway.calls) == 2
    gateway.legacy = False
    upgraded = await service(legacy=False)
    fresh = await upgraded.hydrate(story.seats["张三"], current, None, budget, None)
    assert fresh.meta.llm_calls == 2 and len(gateway.calls) == 4
    assert "旧语义缓存" not in fresh.as_text() and "[动作·公开] 张三：把钥匙放在桌心。" in fresh.as_text()
    assert "[动作·公开]" in gateway.calls[2][1][-1].content  # Actual distiller input, before regeneration.
    again = await upgraded.hydrate(story.seats["张三"], current, None, budget, None)
    assert again.as_text() == fresh.as_text() and again.meta.llm_calls == 0
    await upgraded.hydrate(story.seats["李四"], current, None, budget, None)
    assert len(gateway.calls) == 5 and gateway.calls[-1][0] == "monologue"  # Shared distill, own recollection.
