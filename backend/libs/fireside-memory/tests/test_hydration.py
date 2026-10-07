"""AC-MEM-01/03/06/07、T-MEM-08/09：hydrate 集成测试（只读路径上调用，缓存走 SqlCacheStore 短事务）。"""

from __future__ import annotations

import pytest
from fireside_store.orm.transaction import transaction_scope
from fireside_store.testing import seed
from fireside_world.application import EntityService
from fireside_world.domain.model import ProfilePatch

from fireside_memory import Budget, HydratedContext


async def _hydrate(story, svc, helpers, who, act_id, upto=None) -> HydratedContext:
    return await svc.hydrate(story.seats[who], act_id, upto, helpers.BIG, helpers.ATTR)


async def _two_act_story(story_factory):
    s = await story_factory(["张三", "李四", "王五"])
    a1 = await s.open_act()
    await s.say(a1, "张三", "张三说：雨停了。")
    await s.say(a1, "李四", "李四说：我去码头。")
    p = await s.private(a1, ["张三", "李四"])
    await s.say(a1, "张三", "张三低声：钥匙在我这。", sub=p)
    await s.commit(a1)
    a2 = await s.open_act()
    await s.say(a2, "王五", "王五说：谁见过那把钥匙？")
    return s, a1, a2


async def test_same_input_same_text(story_factory, helpers):
    """AC-MEM-01：同输入两次 hydrate，as_text 字面相同；第二次全部命中缓存。"""
    s, _a1, a2 = await _two_act_story(story_factory)
    svc, d = await helpers.make_service(s.env)
    first = await _hydrate(s, svc, helpers, "张三", a2)
    second = await _hydrate(s, svc, helpers, "张三", a2)
    assert first.as_text() == second.as_text()
    assert first.meta.llm_calls > 0
    assert second.meta.llm_calls == 0
    assert second.meta.cache_misses == 0
    assert "钥匙在我这" in first.as_text()
    # 王五不在私聊里：看不到私聊原文
    other = await _hydrate(s, svc, helpers, "王五", a2)
    assert "钥匙在我这" not in other.as_text()
    assert "雨停了" in other.as_text()


async def test_recent_raw_events_shape(story_factory, helpers):
    s, _a1, a2 = await _two_act_story(story_factory)
    svc, _ = await helpers.make_service(s.env)
    ctx = await _hydrate(s, svc, helpers, "李四", a2)
    assert [e.seq for e in ctx.recent_raw_events] == [1]
    e = ctx.recent_raw_events[0]
    assert e.speaker == "王五" and e.kind == "speech" and e.sub_channel_id is None
    assert ctx.profile_block.name == "李四" and ctx.profile_block.motivation
    assert all(b.form == "monologue" and b.text.startswith("【我·李四】") for b in ctx.memory_segments)
    # upto_seq 截断当前幕
    ctx0 = await _hydrate(s, svc, helpers, "李四", a2, upto=0)
    assert ctx0.recent_raw_events == ()


async def test_inner_thoughts_share_budget_estimate_and_remain_seat_scoped(story_factory, helpers):
    s = await story_factory(["张三", "李四"])
    act = await s.open_act()
    for i in range(5):
        await s.say(act, "张三", f"念头{i}" + "想" * 240, kind="inner_monologue")
    await s.say(act, "李四", "其他角色的独白不能进入张三上下文", kind="inner_monologue")
    svc, _ = await helpers.make_service(s.env)
    small = Budget(model_id="test", context_window=340, reserve_for_output=0)
    ctx = await svc.hydrate(s.seats["张三"], act, None, small, helpers.ATTR)
    assert ctx.meta.tokens_total == len(ctx.as_text()) <= 340
    assert ctx.meta.tokens_total == sum(ctx.meta.tokens_by_block.values())
    assert ctx.meta.tokens_by_block["inner_thoughts"] > 0
    assert "inner_thoughts_truncated" in ctx.meta.truncated
    assert ctx.inner_thoughts == ("念头4" + "想" * 240,)
    assert "其他角色" not in ctx.as_text()
    # 300只按内容够放一条独白，计入所有标题与分隔符后必须省略。
    tighter = await svc.hydrate(
        s.seats["张三"], act, None, Budget(model_id="test", context_window=300, reserve_for_output=0), helpers.ATTR
    )
    assert tighter.inner_thoughts == ()
    assert tighter.meta.tokens_total == len(tighter.as_text()) <= 300
    estimate = await svc.estimate(s.seats["张三"], act, helpers.BIG, helpers.ATTR)
    full = await svc.hydrate(s.seats["张三"], act, None, helpers.BIG, helpers.ATTR)
    assert estimate.est_tokens >= sum(len(t) for t in full.inner_thoughts)
    assert estimate.est_tokens == full.meta.tokens_total
    tiny = await svc.hydrate(
        s.seats["张三"], act, None, Budget(model_id="test", context_window=80, reserve_for_output=0), helpers.ATTR
    )
    assert tiny.inner_thoughts == ()
    assert tiny.meta.tokens_by_block["inner_thoughts"] == 0
    assert tiny.meta.tokens_total <= 80


async def test_branch_shares_cache(story_factory, helpers):
    """AC-MEM-03：分岔前的段在新分支上 0 次蒸馏 / 独白调用。"""
    s = await story_factory(["张三", "李四", "王五"])
    acts = []
    for i in range(3):
        a = await s.open_act()
        await s.say(a, "张三", f"第{i}幕张三开口。")
        p = await s.private(a, ["李四", "王五"])
        await s.say(a, "李四", f"第{i}幕李四私语。", sub=p)
        await s.commit(a)
        acts.append(a)
    draft_a = await s.open_act()
    svc, d = await helpers.make_service(s.env)
    for who in ("张三", "李四", "王五"):
        await _hydrate(s, svc, helpers, who, draft_a)
    assert d.distiller.calls == 6  # 3 幕 × (主公屏 + 私聊)
    b = await s.branch_from(acts[-1])
    draft_b = await s.open_act(branch_id=b)
    before = (d.distiller.calls, d.monologuer.calls)
    for who in ("张三", "李四", "王五"):
        ctx = await _hydrate(s, svc, helpers, who, draft_b)
        assert ctx.meta.llm_calls == 0
    assert (d.distiller.calls, d.monologuer.calls) == before


async def test_distill_once_per_segment(story_factory, helpers):
    """AC-MEM-06：4 角色 6 段 → 蒸馏 6 次、独白 ≤ 24 次；第二次全量 hydrate 0 次。"""
    names = ["甲一", "乙二", "丙三", "丁四"]
    s = await story_factory(names)
    for _ in range(2):
        a = await s.open_act()
        await s.say(a, "甲一", "甲一说话。")
        p1 = await s.private(a, ["甲一", "乙二"])
        await s.say(a, "乙二", "乙二私语。", sub=p1)
        p2 = await s.private(a, ["丙三", "丁四"])
        await s.say(a, "丁四", "丁四私语。", sub=p2)
        await s.commit(a)
    cur = await s.open_act()
    svc, d = await helpers.make_service(s.env)
    for n in names:
        await _hydrate(s, svc, helpers, n, cur)
    assert d.distiller.calls == 6
    assert d.monologuer.calls <= 24
    calls = (d.distiller.calls, d.monologuer.calls)
    for n in names:
        assert (await _hydrate(s, svc, helpers, n, cur)).meta.llm_calls == 0
    assert (d.distiller.calls, d.monologuer.calls) == calls


async def test_beliefs_and_secret_facts(env, helpers):
    """AC-MEM-07：initial_beliefs 进 beliefs；secret(known_by=[周衡]) 不进张三的 known_facts。"""
    sd = await seed(env)
    async with env.write():
        await (await env.load(EntityService)).update_entity(
            sd.entity_ids["张三"], profile=ProfilePatch(initial_beliefs=("兄长死于矿难",))
        )
    svc, _ = await helpers.make_service(env)
    zs = await svc.hydrate(sd.seat_ids["张三"], sd.act_id, None, helpers.BIG, helpers.ATTR)
    zh = await svc.hydrate(sd.seat_ids["周衡"], sd.act_id, None, helpers.BIG, helpers.ATTR)
    assert "兄长死于矿难" in zs.beliefs
    zs_facts = {f.statement for f in zs.known_facts}
    assert "周衡是签字人之一" not in zs_facts
    assert "周衡是签字人之一" not in zs.as_text()
    assert "周衡是签字人之一" in {f.statement for f in zh.known_facts}
    # 自身设定排在最前
    assert zs.known_facts[0].statement == "张三有一把黄铜钥匙"


async def test_driver_seat_rejected(env, helpers):
    sd = await seed(env)
    svc, _ = await helpers.make_service(env)
    with pytest.raises(ValueError):
        await svc.hydrate(sd.driver_seat_id, sd.act_id, None, helpers.BIG, helpers.ATTR)


async def test_estimate_makes_no_model_calls(story_factory, helpers):
    """T-MEM-08：estimate 用"调用即失败"替身也能完成。"""
    s, _a1, a2 = await _two_act_story(story_factory)
    boom = helpers.Exploding()
    est_svc = await helpers.build_service(
        s.env, distiller=boom, monologuer=boom, compactor=boom, token_counter=helpers.CharCounter()
    )
    est = await est_svc.estimate(s.seats["张三"], a2, helpers.BIG)
    assert est.pending_distills == 2 and est.pending_monologues == 2
    assert est.est_tokens > 0
    # 用同一缓存 hydrate 后，estimate 显示全部命中（替身 model id 需一致，故用相同 model_for）
    svc, _ = await helpers.make_service(s.env)
    await _hydrate(s, svc, helpers, "张三", a2)
    est2 = await svc.estimate(s.seats["张三"], a2, helpers.BIG)
    assert est2.pending_distills == 0 and est2.pending_monologues == 0


async def test_prewarm_then_hydrate_hits_cache(story_factory, helpers):
    """T-MEM-09：prewarm 后首个 hydrate 蒸馏调用 0 次。"""
    s = await story_factory(["张三", "李四"])
    a1 = await s.open_act()
    await s.say(a1, "张三", "开场。")
    p = await s.private(a1, ["张三", "李四"])
    await s.say(a1, "李四", "私语。", sub=p)
    await s.commit(a1)
    svc, d = await helpers.make_service(s.env)
    n = await svc.prewarm(a1, helpers.ATTR)
    assert n == d.distiller.calls + d.monologuer.calls and d.distiller.calls == 2
    a2 = await s.open_act()
    before = d.distiller.calls + d.monologuer.calls
    for who in ("张三", "李四"):
        assert (await _hydrate(s, svc, helpers, who, a2)).meta.llm_calls == 0
    assert d.distiller.calls + d.monologuer.calls == before


async def test_cache_tables_are_rebuildable(story_factory, helpers):
    """V-7a：清空缓存表后重算 == 原值（确定性替身）。"""
    s, _a1, a2 = await _two_act_story(story_factory)
    svc, _ = await helpers.make_service(s.env)
    before = (await _hydrate(s, svc, helpers, "李四", a2)).as_text()
    await s.env.db.clear_caches()
    after = await _hydrate(s, svc, helpers, "李四", a2)
    assert after.meta.llm_calls > 0
    assert after.as_text() == before
