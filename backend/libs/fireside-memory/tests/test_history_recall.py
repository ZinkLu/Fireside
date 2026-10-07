"""历史原文补充：真实 SQLite 来源/权限、摘要漏收、整条预算与零额外模型调用。"""

from dataclasses import replace

import pytest
from fireside_channel.application import ChannelEventService, ChannelService
from fireside_channel.domain.model import Author, Content
from fireside_memory import Budget, HistoryRecall, MemoryConfig
from fireside_memory.domain.retrieval import rank_history_events
from fireside_rehearsal.application.cast import RepoCastProvider
from fireside_world.domain.model import ProfilePatch


class OmittingDistiller:
    """有意漏掉具体线索；保持固定缓存身份，不能靠摘要原样拼接通过回归。"""

    prompt_version = "history-recall-test"

    def __init__(self):
        self.calls = 0

    def model_for(self, attribution):
        return "test-distill"

    async def distill(self, segment, attribution):
        self.calls += 1
        return "几人继续交谈。"


def _doubles(helpers):
    doubles = helpers.Doubles()
    doubles.distiller = OmittingDistiller()
    return doubles


def _calls(doubles):
    return doubles.distiller.calls, doubles.monologuer.calls, doubles.compactor.calls


async def _service(story, helpers, doubles, **config):
    return (
        await helpers.make_service(
            story.env, doubles=doubles, config=MemoryConfig(history_recall_tokens=4096, **config)
        )
    )[0]


def _assert_counted(ctx, helpers, budget):
    actual = helpers.CharCounter().count(ctx.as_text(), budget.model_id)
    assert ctx.meta.tokens_total == actual
    assert sum(ctx.meta.tokens_by_block.values()) == actual
    assert actual <= budget.context_window - budget.reserve_for_output


@pytest.mark.parametrize("query", ["林舟提过的北门货单是什么？", "林舟"], ids=["keywords", "speaker-only"])
async def test_original_speech_survives_lossy_summary_with_source_and_without_new_fact(story_factory, helpers, query):
    story = await story_factory(["沈遥", "林舟"])
    past = await story.open_act()
    original = "我那晚在北门核对货单。\n这只是我的说法，没人给我作证。"
    source_id = await story.say(past, "林舟", original)
    await story.commit(past)
    current = await story.open_act()
    await story.say(current, "沈遥", query)
    doubles = _doubles(helpers)
    service = await _service(story, helpers, doubles)
    before_facts = await story.repos.facts.by_world(story.world_id)
    ctx = await service.hydrate(story.seats["沈遥"], current, None, helpers.BIG, helpers.ATTR)
    assert all(original not in block.text for block in ctx.memory_segments)
    assert ctx.history_recall is not None and len(ctx.history_recall.excerpts) == 1
    excerpt = ctx.history_recall.excerpts[0]
    event = excerpt.event
    assert (event.id, event.act_id, event.seq, event.kind) == (source_id, past, 1, "speech")
    assert (event.author_kind, event.author_seat_id, event.speaker) == ("seat", story.seats["林舟"], "林舟")
    assert event.sub_channel_id is None and event.text == original and excerpt.act_depth == 1
    rendered = ctx.history_recall.as_text()
    assert source_id in rendered and past in rendered and "[台词·公开]" in rendered
    assert original in rendered and "台词仅是当时的说法" in rendered
    assert await story.repos.facts.by_world(story.world_id) == before_facts
    assert ctx.known_facts == ()
    assert (ctx.meta.history_recall_candidates, ctx.meta.history_recall_matches) == (1, 1)
    assert (ctx.meta.history_recall_selected, ctx.meta.history_recall_omitted) == (1, 0)
    base = replace(ctx, history_recall=None)
    assert ctx.meta.tokens_by_block["history_recall"] == len(ctx.as_text()) - len(base.as_text())
    _assert_counted(ctx, helpers, helpers.BIG)


async def test_raw_sources_obey_audience_branch_cutoff_and_event_kind(story_factory, helpers):
    story = await story_factory(["沈遥", "林舟", "赵宁"])
    past = await story.open_act()
    public = await story.say(past, "林舟", "木箱 PUBLIC 已经登记。")
    unmatched = await story.say(past, "林舟", "翡翠凭条 OLD_UNMATCHED。")
    own_sub = await story.private(past, ["沈遥", "林舟"])
    own_private = await story.say(past, "林舟", "木箱 OWN_PRIVATE 留在后院。", sub=own_sub)
    hidden_sub = await story.private(past, ["林舟", "赵宁"])
    hidden = await story.say(past, "林舟", "木箱 HIDDEN_PRIVATE 藏着密信。", sub=hidden_sub)
    inner = await story.say(past, "沈遥", "木箱 OWN_INNER 可能是假的。", kind="inner_monologue")
    await story.say(past, "赵宁", "木箱 HIDDEN_INNER 与我有关。", kind="inner_monologue")
    await story.direct(past, "沈遥", "木箱 DIRECTOR_NOTE 可以留待以后再问。")
    await story.commit(past)
    side = await story.branch_from(past)
    sibling = await story.open_act(branch_id=side)
    sibling_id = await story.say(sibling, "林舟", "木箱 SIBLING 已经卖掉。")
    await story.commit(sibling)
    current = await story.open_act()
    current_id = await story.say(current, "沈遥", "请核对木箱。")
    cutoff = (await story.repos.events.get(current_id)).seq
    future = await story.say(current, "沈遥", "翡翠凭条 FUTURE_QUERY 在哪里？")
    service = await _service(story, helpers, _doubles(helpers))
    ctx = await service.hydrate(story.seats["沈遥"], current, cutoff, helpers.BIG, helpers.ATTR)
    assert ctx.history_recall is not None
    sources = [excerpt.event for excerpt in ctx.history_recall.excerpts]
    assert [event.id for event in sources] == [public, own_private]
    assert all(event.id not in {hidden, sibling_id, inner, current_id, future, unmatched} for event in sources)
    assert sources[1].sub_channel_id == own_sub and sources[1].sub_channel_kind == "private"
    raw = ctx.history_recall.as_text()
    assert "[台词·私下]" in raw and own_sub in raw
    assert all(marker not in raw for marker in ["OWN_INNER", "DIRECTOR_NOTE", "FUTURE_QUERY", "SIBLING"])
    assert "OWN_INNER" in "\n".join(ctx.inner_thoughts)
    assert [event.id for event in ctx.recent_raw_events] == [current_id]
    assert all(marker not in ctx.as_text() for marker in ["HIDDEN_PRIVATE", "HIDDEN_INNER", "FUTURE_QUERY", "SIBLING"])
    # 当前幕截止后才出现的 query 不能影响历史筛选；未匹配原文仍计入覆盖范围。
    assert (ctx.meta.history_recall_candidates, ctx.meta.history_recall_matches) == (3, 2)
    _assert_counted(ctx, helpers, helpers.BIG)


@pytest.mark.parametrize("kind,label", [("action", "动作"), ("narration", "旁白"), ("adjudication_result", "裁定")])
async def test_allowed_history_kinds_keep_original_semantics(story_factory, helpers, kind, label):
    story = await story_factory(["沈遥", "林舟"])
    if kind == "adjudication_result":
        async with story.env.write():
            channel = await story.repos.channels.get(story.channel_id)
            await (await story.env.load(ChannelService)).update_permissions(
                story.channel_id, replace(channel.permissions, preset="custom", adjudication=True)
            )
    past = await story.open_act()
    text = "木箱留在门口。"
    if kind == "action":
        source_id = await story.say(past, "林舟", text, kind=kind)
    else:
        async with story.env.write():
            source = await (await story.env.load(ChannelEventService)).append_event(
                await story.env.load(RepoCastProvider),
                channel_id=story.channel_id,
                act_id=past,
                kind=kind,
                author=Author.system(),
                content=Content(text=text),
            )
        source_id = source.id
    await story.commit(past)
    current = await story.open_act()
    await story.say(current, "沈遥", "木箱怎么处置？")
    service = await _service(story, helpers, _doubles(helpers))
    ctx = await service.hydrate(story.seats["沈遥"], current, None, helpers.BIG, helpers.ATTR)
    assert ctx.history_recall is not None
    event = ctx.history_recall.excerpts[0].event
    assert (event.id, event.kind, event.text) == (source_id, kind, text)
    assert f"[{label}·公开]" in ctx.history_recall.as_text()


async def test_same_text_different_events_survive_but_same_source_id_is_deduplicated(story_factory, helpers):
    story = await story_factory(["沈遥", "林舟"])
    past = await story.open_act()
    first = await story.say(past, "林舟", "木箱还在。")
    second = await story.say(past, "林舟", "木箱还在。")
    await story.commit(past)
    current = await story.open_act()
    await story.say(current, "沈遥", "木箱？")
    doubles = _doubles(helpers)
    service = await _service(story, helpers, doubles)
    ctx = await service.hydrate(story.seats["沈遥"], current, None, helpers.BIG, helpers.ATTR)
    assert ctx.history_recall is not None
    events = tuple(excerpt.event for excerpt in ctx.history_recall.excerpts)
    assert [event.id for event in events] == [first, second]
    assert events[0].text == events[1].text
    candidates = rank_history_events("木箱", (*events, events[0]), current_act_id=current, depth={past: 1, current: 2})
    assert candidates.eligible_count == 2
    assert [excerpt.event.id for excerpt in candidates.ranked] == [first, second]
    limited = await _service(story, helpers, doubles, history_recall_limit=1)
    selected = await limited.hydrate(story.seats["沈遥"], current, None, helpers.BIG, helpers.ATTR)
    assert [excerpt.event.id for excerpt in selected.history_recall.excerpts] == [first]
    assert selected.meta.history_recall_selected == selected.meta.history_recall_omitted == 1
    assert selected.meta.llm_calls == 0


async def test_disabled_recall_reuses_same_summary_cache_without_added_calls(story_factory, helpers):
    story = await story_factory(["沈遥", "林舟"])
    past = await story.open_act()
    source_id = await story.say(past, "林舟", "木箱原文 CACHE_SOURCE。")
    await story.commit(past)
    current = await story.open_act()
    await story.say(current, "沈遥", "木箱？")
    doubles = _doubles(helpers)
    disabled, _ = await helpers.make_service(story.env, doubles=doubles, config=MemoryConfig(history_recall_tokens=0))
    base = await disabled.hydrate(story.seats["沈遥"], current, None, helpers.BIG, helpers.ATTR)
    calls = _calls(doubles)
    assert base.history_recall is None and source_id not in base.as_text()
    assert base.meta.history_recall_candidates == 0 and base.meta.history_recall_selected == 0
    enabled = await _service(story, helpers, doubles)
    ctx = await enabled.hydrate(story.seats["沈遥"], current, None, helpers.BIG, helpers.ATTR)
    assert ctx.history_recall is not None and source_id in ctx.history_recall.as_text()
    assert ctx.meta.llm_calls == 0 and ctx.meta.cache_misses == 0
    assert _calls(doubles) == calls and ctx.memory_segments == base.memory_segments
    assert replace(ctx, history_recall=None).as_text() == base.as_text()
    again = await disabled.hydrate(story.seats["沈遥"], current, None, helpers.BIG, helpers.ATTR)
    assert again.history_recall is None and again.as_text() == base.as_text()
    assert again.meta.llm_calls == 0 and _calls(doubles) == calls
    _assert_counted(base, helpers, helpers.BIG)
    _assert_counted(ctx, helpers, helpers.BIG)


async def test_budget_skips_oversized_best_match_and_keeps_complete_shorter_source(story_factory, helpers):
    story = await story_factory(["沈遥", "林舟"])
    past = await story.open_act()
    long_text = "木箱" * 900
    long_id = await story.say(past, "林舟", long_text)
    short_text = "木箱放在桌边，暂时没人碰它。"
    short_id = await story.say(past, "林舟", short_text)
    await story.commit(past)
    current = await story.open_act()
    await story.say(current, "沈遥", "木箱？")
    doubles = _doubles(helpers)
    service = await _service(story, helpers, doubles)
    full = await service.hydrate(story.seats["沈遥"], current, None, helpers.BIG, helpers.ATTR)
    assert full.history_recall is not None
    assert [e.event.id for e in full.history_recall.excerpts] == [long_id, short_id]
    candidates = rank_history_events(
        "木箱",
        tuple(e.event for e in full.history_recall.excerpts),
        current_act_id=current,
        depth={past: 1, current: 2},
    )
    assert candidates.ranked[0].event.id == long_id  # 必须先遇到超长项，不能靠短项排名领先通过。
    short_excerpt = next(e for e in full.history_recall.excerpts if e.event.id == short_id)
    exactly_one = HistoryRecall(excerpts=(short_excerpt,), candidate_count=2, matched_count=2)
    config = MemoryConfig(history_recall_tokens=len(exactly_one.as_text()))
    limited, _ = await helpers.make_service(story.env, doubles=doubles, config=config)
    base = replace(full, history_recall=None)
    output_reserve = 37
    expected = replace(base, history_recall=exactly_one)
    budget = Budget(
        model_id="test", context_window=len(expected.as_text()) + output_reserve, reserve_for_output=output_reserve
    )
    calls = _calls(doubles)
    ctx = await limited.hydrate(story.seats["沈遥"], current, None, budget, helpers.ATTR)
    assert ctx.history_recall == exactly_one
    assert ctx.history_recall.excerpts[0].event.text == short_text
    assert long_id not in ctx.history_recall.as_text() and long_text not in ctx.as_text()
    assert "其余未展示，不代表未发生" in ctx.history_recall.as_text()
    assert (ctx.meta.history_recall_selected, ctx.meta.history_recall_omitted) == (1, 1)
    assert "history_recall_omitted" in ctx.meta.truncated
    assert ctx.meta.llm_calls == 0 and _calls(doubles) == calls
    _assert_counted(ctx, helpers, budget)


@pytest.mark.parametrize("limit_source", ["context", "supplement"])
async def test_supplement_uses_only_remaining_budget_and_reports_no_room(story_factory, helpers, limit_source):
    story = await story_factory(["沈遥", "林舟"])
    past = await story.open_act()
    source_id = await story.say(past, "林舟", "木箱在门口。")
    await story.commit(past)
    current = await story.open_act()
    await story.say(current, "沈遥", "木箱？")
    doubles = _doubles(helpers)
    disabled, _ = await helpers.make_service(story.env, doubles=doubles, config=MemoryConfig(history_recall_tokens=0))
    base = await disabled.hydrate(story.seats["沈遥"], current, None, helpers.BIG, helpers.ATTR)
    service, _ = await helpers.make_service(
        story.env,
        doubles=doubles,
        config=MemoryConfig(history_recall_tokens=1 if limit_source == "supplement" else 4096),
    )
    calls = _calls(doubles)
    reserve = 29
    budget = (
        Budget(model_id="test", context_window=len(base.as_text()) + reserve, reserve_for_output=reserve)
        if limit_source == "context"
        else helpers.BIG
    )
    ctx = await service.hydrate(story.seats["沈遥"], current, None, budget, helpers.ATTR)
    assert ctx.as_text() == base.as_text() and source_id not in ctx.as_text()
    assert ctx.history_recall is None and ctx.meta.tokens_by_block["history_recall"] == 0
    assert (ctx.meta.history_recall_candidates, ctx.meta.history_recall_matches) == (1, 1)
    assert (ctx.meta.history_recall_selected, ctx.meta.history_recall_omitted) == (0, 1)
    assert "history_recall_omitted" in ctx.meta.truncated
    assert ctx.meta.llm_calls == 0 and _calls(doubles) == calls
    _assert_counted(ctx, helpers, budget)


async def test_cold_estimate_includes_source_supplement_without_calling_models(story_factory, helpers):
    story = await story_factory(["沈遥", "林舟"])
    past = await story.open_act()
    await story.say(past, "林舟", "木箱在门口。")
    await story.commit(past)
    current = await story.open_act()
    await story.say(current, "沈遥", "木箱？")
    boom = helpers.Exploding()
    estimates = []
    for token_limit in (0, 4096):
        service = await helpers.build_service(
            story.env,
            config=MemoryConfig(history_recall_tokens=token_limit),
            distiller=boom,
            monologuer=boom,
            compactor=boom,
            token_counter=helpers.CharCounter(),
        )
        estimate = await service.estimate(story.seats["沈遥"], current, helpers.BIG, helpers.ATTR)
        assert estimate.pending_distills == estimate.pending_monologues == 1
        assert estimate.pending_compacts == 0
        estimates.append(estimate)
    assert estimates[1].est_tokens > estimates[0].est_tokens


async def test_estimate_accounts_for_cached_raw_supplement_without_model_calls(story_factory, helpers, monkeypatch):
    story = await story_factory(["沈遥", "林舟"])
    past = await story.open_act()
    await story.say(past, "林舟", "木箱在门口。")
    await story.commit(past)
    current = await story.open_act()
    await story.say(current, "沈遥", "木箱？")
    doubles = _doubles(helpers)
    service = await _service(story, helpers, doubles)
    ctx = await service.hydrate(story.seats["沈遥"], current, None, helpers.BIG, helpers.ATTR)
    calls = _calls(doubles)

    async def forbidden(*args, **kwargs):
        raise AssertionError("estimate must not make model calls")

    monkeypatch.setattr(doubles.distiller, "distill", forbidden)
    monkeypatch.setattr(doubles.monologuer, "rewrite", forbidden)
    monkeypatch.setattr(doubles.compactor, "compact", forbidden)
    estimate = await service.estimate(story.seats["沈遥"], current, helpers.BIG, helpers.ATTR)
    assert estimate.pending_distills == estimate.pending_monologues == estimate.pending_compacts == 0
    assert estimate.est_tokens == ctx.meta.tokens_total == len(ctx.as_text())
    assert _calls(doubles) == calls


async def test_uncompressible_base_keeps_explicit_over_budget_without_raw_supplement(story_factory, helpers):
    story = await story_factory(
        ["沈遥", "林舟"], profiles={"沈遥": ProfilePatch(persona="不可丢弃的档案" * 100, motivation="木箱")}
    )
    past = await story.open_act()
    await story.say(past, "林舟", "木箱在门口。")
    await story.commit(past)
    current = await story.open_act()
    service = await _service(story, helpers, _doubles(helpers))
    budget = Budget(model_id="test", context_window=100, reserve_for_output=0)
    ctx = await service.hydrate(story.seats["沈遥"], current, None, budget, helpers.ATTR)
    assert ctx.history_recall is None
    assert ctx.meta.tokens_total == len(ctx.as_text()) > budget.context_window
    assert "over_budget" in ctx.meta.truncated and "history_recall_omitted" in ctx.meta.truncated
