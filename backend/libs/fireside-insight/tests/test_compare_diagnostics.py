"""AC-INS-03 / 04 / 05 / 06 / 07、T-INS-17：对照、衰减、悬置、死设定、桌外信号、观测缓存。"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

import pytest
from fireside_channel.domain.model import Event
from fireside_kernel.errors import ErrorCode, NotFound, ProviderError, ValidationError
from fireside_kernel.triple import Triple
from fireside_store.orm.session import close_current_session

from fireside_insight import CompareService, DeadFactsService, DiagnosticsService, InsightCommonService, OocLabel

if TYPE_CHECKING:
    from conftest import Play, PlayFactory


async def _forked(play_factory: PlayFactory, **kw: Any) -> tuple[Play, list[str], str, tuple[str, str, str, str]]:
    p = await play_factory(**kw)
    E = p.ents
    acts = await p.advance(8)
    b = await p.branch_from(acts[-1])
    # 正传：第 9 幕李四死去
    a9 = await p.open_act()
    e9 = await p.narrate(
        a9, "李四倒在雨里。", Triple(subject=E["李四"], predicate="status_is", object={"literal": "已死"})
    )
    f9 = await p.act_fact(
        a9,
        "李四死了",
        Triple(subject=E["李四"], predicate="status_is", object={"literal": "已死"}),
        source_event_ids=(e9,),
    )
    await p.commit(a9)
    await p.advance(3)  # → 12
    # 另一条线：第 9 幕李四出逃
    b9 = await p.open_act(branch_id=b)
    eb9 = await p.narrate(
        b9, "李四逃出了城。", Triple(subject=E["李四"], predicate="status_is", object={"literal": "出逃"})
    )
    fb9 = await p.act_fact(
        b9,
        "李四逃走了",
        Triple(subject=E["李四"], predicate="status_is", object={"literal": "出逃"}),
        source_event_ids=(eb9,),
    )
    await p.commit(b9)
    await p.advance(2, branch_id=b)  # → 11
    return p, acts, b, (e9, f9, eb9, fb9)


async def test_compare_fork(play_factory: PlayFactory) -> None:
    """T-INS-04。"""
    p, acts, b, (e9, f9, eb9, fb9) = await _forked(play_factory)
    async with p.env.read() as u:
        c = await (await p.env.load(CompareService)).compare(p.channel_id, p.branch_id, b)
    assert c.fork_act_id == acts[-1] and c.fork_depth == 8
    assert [d.depth for d in c.per_depth_diff] == [9, 10, 11]
    assert all(d.count == 2 for d in c.per_depth_diff)
    assert c.a.depth == 12 and c.b.depth == 11
    assert c.terminal_diffs and c.terminal_diffs[0].entity_id == p.ents["李四"]
    assert [x.fact_id for x in c.terminal_diffs[0].a_facts] == [f9]
    assert [x.fact_id for x in c.terminal_diffs[0].b_facts] == [fb9]
    ex = {x.event_id: x for x in c.exclusive_events}
    assert ex[e9].fact_ids == (f9,) and ex[e9].branch_id == p.branch_id and ex[e9].act_depth == 9
    assert ex[eb9].fact_ids == (fb9,) and ex[eb9].branch_id == b
    assert [(f.entity_id, f.a_status, f.b_status) for f in c.fates] == [(p.ents["李四"], "已死", "出逃")]
    assert c.note and "第十二幕" in c.note


async def test_compare_validation(play_factory: PlayFactory) -> None:
    p, _acts, b, _ = await _forked(play_factory)
    async with p.env.read() as u:
        with pytest.raises(ValidationError):
            await (await p.env.load(CompareService)).compare(p.channel_id, b, b)
        with pytest.raises(NotFound):
            await (await p.env.load(CompareService)).compare(p.channel_id, p.branch_id, "brn_nope")
    q = await play_factory()
    await q.advance(1)
    async with q.env.write():
        from fireside_timeline.application.service import TimelineService

        empty = await (await q.env.load(TimelineService))._new_branch(q.channel_id, tip=None, name="空线")
    async with q.env.read() as u:
        with pytest.raises(ValidationError) as ei:
            await (await q.env.load(CompareService)).compare(q.channel_id, q.branch_id, empty.id)
    assert ei.value.message == "这条线还没有定稿的幕"


async def test_compare_same_triple_not_exclusive(play_factory: PlayFactory) -> None:
    """两条线各自发生同一件事（三元组相同、措辞不同）→ 不算独占。"""
    p = await play_factory()
    E = p.ents
    acts = await p.advance(2)
    b = await p.branch_from(acts[-1])
    t = Triple(subject=E["张三"], predicate="located_in", object=E["酒馆"])
    a3 = await p.open_act()
    await p.narrate(a3, "张三走进了酒馆。", t)
    await p.commit(a3)
    b3 = await p.open_act(branch_id=b)
    await p.narrate(b3, "张三推门进了城南酒馆。", t)
    await p.commit(b3)
    async with p.env.read() as u:
        c = await (await p.env.load(CompareService)).compare(p.channel_id, p.branch_id, b)
    assert c.exclusive_events == ()
    assert [d.count for d in c.per_depth_diff] == [0]


async def test_compare_cache_and_world_rev(play_factory: PlayFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """T-INS-17：tip 不变时第二次命中缓存；世界设定变化 → 重算。"""
    p, _acts, b, _ = await _forked(play_factory)
    calls: list[int] = []
    real = CompareService.compute_comparison

    async def counting(self: CompareService, *a: Any, **k: Any) -> Any:
        calls.append(1)
        return await real(self, *a, **k)

    monkeypatch.setattr(CompareService, "compute_comparison", counting)
    cache = p.cache()
    async with p.env.read() as u:
        c1 = await (await p.env.load(CompareService)).compare(p.channel_id, p.branch_id, b, cache=cache)
    async with p.env.read() as u:
        c2 = await (await p.env.load(CompareService)).compare(p.channel_id, p.branch_id, b, cache=cache)
    assert len(calls) == 1 and c1 == c2
    await p.world_fact("城里有宵禁")
    async with p.env.read() as u:
        await (await p.env.load(CompareService)).compare(p.channel_id, p.branch_id, b, cache=cache)
    assert len(calls) == 2
    # 写事务内无独立缓存时用 repos.derived_cache（与独立缓存同一张表，故直接命中）
    async with p.env.write() as u:
        await (await p.env.load(CompareService)).compare(p.channel_id, p.branch_id, b)
        assert await u.derived_cache.count("compare") >= 1
    assert len(calls) == 2
    # V-7a：清空缓存表后重算 == 原值
    await p.env.db.clear_caches()
    async with p.env.write() as u:
        c3 = await (await p.env.load(CompareService)).compare(p.channel_id, p.branch_id, b)
    assert len(calls) == 3
    async with p.env.read() as u:
        assert await (await p.env.load(CompareService)).compare(p.channel_id, p.branch_id, b) == c3
    assert len(calls) == 3
    # 只读路径且无独立缓存：照常计算，不写缓存
    await close_current_session()  # 结束只读快照（server 里由请求中间件关闭），否则看不到下面的清空
    await p.env.db.clear_caches()
    async with p.env.read() as u:
        assert await (await p.env.load(CompareService)).compare(p.channel_id, p.branch_id, b) == c3
        assert await (await p.env.load(CompareService)).compare(p.channel_id, p.branch_id, b) == c3
    assert len(calls) == 5


async def test_diagnostics_decay_matches_compare(play_factory: PlayFactory) -> None:
    """T-INS-06：decay 与 Compare 的 per_depth_diff 逐项相等；祖先关系的分支不产生 DecayEntry。"""
    p, acts, b, _ = await _forked(play_factory)
    await p.branch_from(acts[3])  # 祖先：tip 是正传第 4 幕
    async with p.env.read() as u:
        d = await (await p.env.load(DiagnosticsService)).diagnostics(p.channel_id, p.branch_id)
        c = await (await p.env.load(CompareService)).compare(p.channel_id, p.branch_id, b)
    assert len(d.decay) == 1
    assert d.decay[0].other_branch_id == b and d.decay[0].per_depth_diff == c.per_depth_diff
    assert d.decay[0].fork_act_id == acts[-1]
    assert d.open_conflicts.count == 0 and d.thresholds.suspension == 5
    assert d.ooc_signals == () and d.ooc_unclassified == 0


async def test_suspension_alias_and_threshold(play_factory: PlayFactory) -> None:
    """T-INS-05 / 07 / 08：别名命中、阈值单调、单字别名不参与。"""
    p = await play_factory(aliases={"张三": ["张师傅", "张"]})
    a1 = await p.open_act()
    await p.narrate(a1, "张三来到码头。")
    await p.commit(a1)
    await p.advance(8)
    a10 = await p.open_act()
    await p.narrate(a10, "有人喊了一声张师傅。")
    await p.commit(a10)
    await p.advance(5)  # tip = 15
    a16 = await p.open_act()
    await p.narrate(a16, "张 字写在墙上。")  # 单字别名不算提及
    await p.commit(a16)
    async with p.env.read() as u:
        d = await (await p.env.load(DiagnosticsService)).diagnostics(p.channel_id, p.branch_id)
    s = {x.subject_id: x for x in d.suspensions}
    z = s[p.ents["张三"]]
    assert z.last_referenced_depth == 10 and z.introduced_depth == 1 and z.suspended_for == 6
    assert z.label == "张三" and z.subject_kind == "entity"
    tip = await p.tip(p.branch_id)
    common = await p.env.load(InsightCommonService)
    dead_svc = await p.env.load(DeadFactsService)
    async with p.env.read() as u:
        lin = list(await u.acts.lineage(tip))
        wf = await common.load_world_facts(p.world_id, p.channel_id)
        sizes = [
            len(await dead_svc.suspensions_on(p.world_id, p.channel_id, lin, wf, threshold=t)) for t in (7, 6, 5, 4, 3)
        ]
    assert sizes == sorted(sizes)


async def test_dead_facts(play_factory: PlayFactory) -> None:
    """T-INS-09 / 10。"""
    p = await play_factory()
    E = p.ents
    await p.advance(4)
    a5 = await p.open_act()
    await p.narrate(a5, FILLER)
    trait = await p.act_fact(
        a5, "李四酒精过敏", Triple(subject=E["李四"], predicate="has_trait", object={"literal": "酒精过敏"})
    )
    debt = await p.act_fact(a5, "周衡欠张三人情", Triple(subject=E["周衡"], predicate="owes", object=E["张三"]))
    await p.commit(a5)
    await p.advance(7)  # tip = 12
    async with p.env.read() as u:
        dead = {s.subject_id: s for s in await (await p.env.load(DeadFactsService)).dead_facts(p.world_id, p.branch_id)}
    assert dead[trait].suspended_for == 7 and dead[trait].introduced_depth == 5 and dead[trait].subject_kind == "fact"
    assert debt in dead
    # 第 9 幕的总结引用 → 不再是死设定
    tip = await p.tip(p.branch_id)
    async with p.env.read() as u:
        a9 = (await u.acts.lineage_ids(tip))[8]
    async with p.env.write() as u:
        await u.fact_refs.add(trait, a9, "summary")
    # 主宾同现（无引用）也算
    a13 = await p.open_act()
    await p.narrate(a13, "周衡把钱袋推给张三。")
    await p.commit(a13)
    async with p.env.read() as u:
        dead2 = {s.subject_id for s in await (await p.env.load(DeadFactsService)).dead_facts(p.world_id, p.branch_id)}
    assert trait not in dead2 and debt not in dead2


FILLER = "雾很大，港口一片安静。"


class FakeOoc:
    version = "fake1"

    def __init__(self, fail: bool = False) -> None:
        self.calls = 0
        self.fail = fail

    async def classify(self, events: Sequence[Event], *, attribution) -> Sequence[OocLabel]:
        self.calls += 1
        if self.fail:
            raise ProviderError(ErrorCode.E_PROVIDER_UNAVAILABLE, "离线", provider="test")
        tags = ["stuck", "bored", "nonsense"]
        return [OocLabel(e.id, tags[i % 3] if i < 2 else "confused") for i, e in enumerate(events)]


async def _ooc_play(play_factory: PlayFactory) -> tuple[Play, list[str]]:
    from fireside_channel.application.events import ChannelEventService
    from fireside_rehearsal.application.cast import RepoCastProvider

    p = await play_factory(preset="trpg")
    a1 = await p.open_act()
    async with p.env.write():
        sub = await (await p.env.load(ChannelEventService)).open_sub_channel(
            await p.env.load(RepoCastProvider), channel_id=p.channel_id, act_id=a1, kind="ooc"
        )
    quotes = ["我有点卡住了", "这段有点拖", "规则我没看懂"]
    for who, q in zip(("张三", "李四", "周衡"), quotes, strict=True):
        await p.say(a1, who, q, kind="ooc", sub=sub.id)
    await p.commit(a1)
    return p, quotes


async def test_ooc_signals_cached(play_factory: PlayFactory) -> None:
    """T-INS-11：3 条桌外发言 → 3 条信号，tag ∈ 枚举、quote 为原文；第二次 0 次分类。"""
    p, quotes = await _ooc_play(play_factory)
    clf = FakeOoc()
    cache = p.cache()
    async with p.env.read() as u:
        d = await (await p.env.load(DiagnosticsService)).diagnostics(
            p.channel_id, p.branch_id, ooc_classifier=clf, cache=cache
        )
    assert clf.calls == 1
    assert [s.quote for s in d.ooc_signals] == quotes
    assert {s.tag for s in d.ooc_signals} <= {"stuck", "bored", "confused", "meta"}
    assert d.ooc_unclassified == 0
    async with p.env.read() as u:
        d2 = await (await p.env.load(DiagnosticsService)).diagnostics(
            p.channel_id, p.branch_id, ooc_classifier=clf, cache=cache
        )
    assert clf.calls == 1 and d2.ooc_signals == d.ooc_signals


async def test_ooc_classifier_unavailable(play_factory: PlayFactory) -> None:
    """T-INS-12。"""
    p, _ = await _ooc_play(play_factory)
    async with p.env.read() as u:
        d = await (await p.env.load(DiagnosticsService)).diagnostics(
            p.channel_id, p.branch_id, ooc_classifier=FakeOoc(fail=True)
        )
    assert d.ooc_signals == () and d.ooc_unclassified == 3
    async with p.env.read() as u:
        d0 = await (await p.env.load(DiagnosticsService)).diagnostics(p.channel_id, p.branch_id)  # 未配置分类器
    assert d0.ooc_unclassified == 3


async def test_ooc_not_classified_inside_write_transaction(play_factory: PlayFactory) -> None:
    """模型调用不得在写事务内：写事务里调用诊断不触发分类，桌外发言计为未分类。"""
    p, _ = await _ooc_play(play_factory)
    clf = FakeOoc()
    async with p.env.write() as u:
        d = await (await p.env.load(DiagnosticsService)).diagnostics(p.channel_id, p.branch_id, ooc_classifier=clf)
    assert clf.calls == 0 and d.ooc_unclassified == 3


async def test_compare_zero_model_calls(play_factory: PlayFactory) -> None:
    """T-INS-05：组装层注入"调用即失败"的网关后 Compare / 诊断（无分类器）/ 死设定 / 提醒照常；网关计数为 0。"""
    testing = pytest.importorskip("fireside_llm.testing")
    counters = pytest.importorskip("fireside_llm.counters")
    p, _acts, b, _ = await _forked(play_factory)
    token = counters.llm_call_count.set(0)
    testing.TestProviderControl.forbid_all_calls()
    try:
        async with p.env.read() as u:
            await (await p.env.load(CompareService)).compare(p.channel_id, p.branch_id, b)
            await (await p.env.load(DiagnosticsService)).diagnostics(p.channel_id, p.branch_id)
            await (await p.env.load(DeadFactsService)).dead_facts(p.world_id, p.branch_id)
        assert counters.llm_call_count.get() == 0
    finally:
        testing.TestProviderControl.reset()
        counters.llm_call_count.reset(token)
