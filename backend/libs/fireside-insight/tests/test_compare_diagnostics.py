"""AC-INS-03 / 04 / 05 / 06 / 07、T-INS-17：对照、衰减、悬置、死设定、桌外信号、观测缓存。"""

from __future__ import annotations

import pytest
from fireside_kernel.errors import ErrorCode, NotFound, ProviderError, ValidationError
from fireside_kernel.triple import Triple
from fireside_store.repos.caches import SqliteCacheStore

import fireside_insight.application.compare as compare_mod
from fireside_insight import compare, dead_facts, diagnostics


def _forked(play_factory, **kw):
    p = play_factory(**kw)
    E = p.ents
    acts = p.advance(8)
    b = p.branch_from(acts[-1])
    # 正传：第 9 幕李四死去
    a9 = p.open_act()
    e9 = p.narrate(a9, "李四倒在雨里。", Triple(subject=E["李四"], predicate="status_is", object={"literal": "已死"}))
    f9 = p.act_fact(
        a9,
        "李四死了",
        Triple(subject=E["李四"], predicate="status_is", object={"literal": "已死"}),
        source_event_ids=(e9,),
    )
    p.commit(a9)
    p.advance(3)  # → 12
    # 另一条线：第 9 幕李四出逃
    b9 = p.open_act(branch_id=b)
    eb9 = p.narrate(b9, "李四逃出了城。", Triple(subject=E["李四"], predicate="status_is", object={"literal": "出逃"}))
    fb9 = p.act_fact(
        b9,
        "李四逃走了",
        Triple(subject=E["李四"], predicate="status_is", object={"literal": "出逃"}),
        source_event_ids=(eb9,),
    )
    p.commit(b9)
    p.advance(2, branch_id=b)  # → 11
    return p, acts, b, (e9, f9, eb9, fb9)


def test_compare_fork(play_factory):
    """T-INS-04。"""
    p, acts, b, (e9, f9, eb9, fb9) = _forked(play_factory)
    with p.env.uow(readonly=True) as u:
        c = compare(u, p.channel_id, p.branch_id, b)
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


def test_compare_validation(play_factory):
    p, acts, b, _ = _forked(play_factory)
    with p.env.uow(readonly=True) as u:
        with pytest.raises(ValidationError):
            compare(u, p.channel_id, b, b)
        with pytest.raises(NotFound):
            compare(u, p.channel_id, p.branch_id, "brn_nope")
    q = play_factory()
    q.advance(1)
    with q.env.uow() as u:
        from fireside_timeline.application import service as tl

        empty = tl._new_branch(u, q.channel_id, tip=None, name="空线")
        u.commit()
    with q.env.uow(readonly=True) as u, pytest.raises(ValidationError) as ei:
        compare(u, q.channel_id, q.branch_id, empty.id)
    assert ei.value.message == "这条线还没有定稿的幕"


def test_compare_same_triple_not_exclusive(play_factory):
    """两条线各自发生同一件事（三元组相同、措辞不同）→ 不算独占。"""
    p = play_factory()
    E = p.ents
    acts = p.advance(2)
    b = p.branch_from(acts[-1])
    t = Triple(subject=E["张三"], predicate="located_in", object=E["酒馆"])
    a3 = p.open_act()
    p.narrate(a3, "张三走进了酒馆。", t)
    p.commit(a3)
    b3 = p.open_act(branch_id=b)
    p.narrate(b3, "张三推门进了城南酒馆。", t)
    p.commit(b3)
    with p.env.uow(readonly=True) as u:
        c = compare(u, p.channel_id, p.branch_id, b)
    assert c.exclusive_events == ()
    assert [d.count for d in c.per_depth_diff] == [0]


def test_compare_cache_and_world_rev(play_factory, monkeypatch):
    """T-INS-17：tip 不变时第二次命中缓存；世界设定变化 → 重算。"""
    p, _acts, b, _ = _forked(play_factory)
    calls = []
    real = compare_mod.compute_comparison
    monkeypatch.setattr(compare_mod, "compute_comparison", lambda *a, **k: calls.append(1) or real(*a, **k))
    cache = SqliteCacheStore(p.env.uow, table="derived_cache")
    with p.env.uow(readonly=True) as u:
        c1 = compare(u, p.channel_id, p.branch_id, b, cache=cache)
    with p.env.uow(readonly=True) as u:
        c2 = compare(u, p.channel_id, p.branch_id, b, cache=cache)
    assert len(calls) == 1 and c1 == c2
    p.world_fact("城里有宵禁")
    with p.env.uow(readonly=True) as u:
        compare(u, p.channel_id, p.branch_id, b, cache=cache)
    assert len(calls) == 2
    # 写 UoW 内无独立缓存时用 uow.derived_cache（与独立缓存同一张表，故直接命中）
    with p.env.uow() as u:
        compare(u, p.channel_id, p.branch_id, b)
        assert u.derived_cache.count("compare") >= 1
    assert len(calls) == 2
    # V-7a：清空缓存表后重算 == 原值
    p.env.db.clear_caches()
    with p.env.uow() as u:
        c3 = compare(u, p.channel_id, p.branch_id, b)
        u.commit()
    assert len(calls) == 3
    with p.env.uow(readonly=True) as u:
        assert compare(u, p.channel_id, p.branch_id, b) == c3
    assert len(calls) == 3


def test_diagnostics_decay_matches_compare(play_factory):
    """T-INS-06：decay 与 Compare 的 per_depth_diff 逐项相等；祖先关系的分支不产生 DecayEntry。"""
    p, acts, b, _ = _forked(play_factory)
    p.branch_from(acts[3])  # 祖先：tip 是正传第 4 幕
    with p.env.uow(readonly=True) as u:
        d = diagnostics(u, p.channel_id, p.branch_id)
        c = compare(u, p.channel_id, p.branch_id, b)
    assert len(d.decay) == 1
    assert d.decay[0].other_branch_id == b and d.decay[0].per_depth_diff == c.per_depth_diff
    assert d.decay[0].fork_act_id == acts[-1]
    assert d.open_conflicts.count == 0 and d.thresholds.suspension == 5
    assert d.ooc_signals == () and d.ooc_unclassified == 0


def test_suspension_alias_and_threshold(play_factory):
    """T-INS-05 / 07 / 08：别名命中、阈值单调、单字别名不参与。"""
    p = play_factory(aliases={"张三": ["张师傅", "张"]})
    a1 = p.open_act()
    p.narrate(a1, "张三来到码头。")
    p.commit(a1)
    p.advance(8)
    a10 = p.open_act()
    p.narrate(a10, "有人喊了一声张师傅。")
    p.commit(a10)
    p.advance(5)  # tip = 15
    a16 = p.open_act()
    p.narrate(a16, "张 字写在墙上。")  # 单字别名不算提及
    p.commit(a16)
    with p.env.uow(readonly=True) as u:
        d = diagnostics(u, p.channel_id, p.branch_id)
    s = {x.subject_id: x for x in d.suspensions}
    z = s[p.ents["张三"]]
    assert z.last_referenced_depth == 10 and z.introduced_depth == 1 and z.suspended_for == 6
    assert z.label == "张三" and z.subject_kind == "entity"
    from fireside_insight.application.common import load_world_facts
    from fireside_insight.application.dead_facts import suspensions_on

    with p.env.uow(readonly=True) as u:
        lin = list(u.acts.lineage(p.tip(p.branch_id)))
        wf = load_world_facts(u, p.world_id, p.channel_id)
        sizes = [len(suspensions_on(u, p.world_id, p.channel_id, lin, wf, threshold=t)) for t in (7, 6, 5, 4, 3)]
    assert sizes == sorted(sizes)


def test_dead_facts(play_factory):
    """T-INS-09 / 10。"""
    p = play_factory()
    E = p.ents
    p.advance(4)
    a5 = p.open_act()
    p.narrate(a5, FILLER)
    trait = p.act_fact(
        a5, "李四酒精过敏", Triple(subject=E["李四"], predicate="has_trait", object={"literal": "酒精过敏"})
    )
    debt = p.act_fact(a5, "周衡欠张三人情", Triple(subject=E["周衡"], predicate="owes", object=E["张三"]))
    p.commit(a5)
    p.advance(7)  # tip = 12
    with p.env.uow(readonly=True) as u:
        dead = {s.subject_id: s for s in dead_facts(u, p.world_id, p.branch_id)}
    assert dead[trait].suspended_for == 7 and dead[trait].introduced_depth == 5 and dead[trait].subject_kind == "fact"
    assert debt in dead
    # 第 9 幕的总结引用 → 不再是死设定
    with p.env.uow(readonly=True) as u:
        a9 = u.acts.lineage_ids(p.tip(p.branch_id))[8]
    with p.env.uow() as u:
        u.fact_refs.add(trait, a9, "summary")
        u.commit()
    # 主宾同现（无引用）也算
    a13 = p.open_act()
    p.narrate(a13, "周衡把钱袋推给张三。")
    p.commit(a13)
    with p.env.uow(readonly=True) as u:
        dead2 = {s.subject_id for s in dead_facts(u, p.world_id, p.branch_id)}
    assert trait not in dead2 and debt not in dead2


FILLER = "雾很大，港口一片安静。"


class FakeOoc:
    version = "fake1"

    def __init__(self, fail: bool = False) -> None:
        self.calls = 0
        self.fail = fail

    def classify(self, events):
        self.calls += 1
        if self.fail:
            raise ProviderError(ErrorCode.E_PROVIDER_UNAVAILABLE, "离线", provider="test")
        tags = ["stuck", "bored", "nonsense"]
        return [(e.id, tags[i % 3] if i < 2 else "confused") for i, e in enumerate(events)]


def _ooc_play(play_factory):
    from fireside_channel.application import events as ev
    from fireside_rehearsal.application.cast import UowCastProvider

    p = play_factory(preset="trpg")
    a1 = p.open_act()
    with p.env.uow() as u:
        sub = ev.open_sub_channel(u, UowCastProvider(u), channel_id=p.channel_id, act_id=a1, kind="ooc")
        u.commit()
    quotes = ["我有点卡住了", "这段有点拖", "规则我没看懂"]
    for who, q in zip(("张三", "李四", "周衡"), quotes, strict=True):
        p.say(a1, who, q, kind="ooc", sub=sub.id)
    p.commit(a1)
    return p, quotes


def test_ooc_signals_cached(play_factory):
    """T-INS-11：3 条桌外发言 → 3 条信号，tag ∈ 枚举、quote 为原文；第二次 0 次分类。"""
    p, quotes = _ooc_play(play_factory)
    clf = FakeOoc()
    cache = SqliteCacheStore(p.env.uow, table="derived_cache")
    with p.env.uow(readonly=True) as u:
        d = diagnostics(u, p.channel_id, p.branch_id, ooc_classifier=clf, cache=cache)
    assert clf.calls == 1
    assert [s.quote for s in d.ooc_signals] == quotes
    assert {s.tag for s in d.ooc_signals} <= {"stuck", "bored", "confused", "meta"}
    assert d.ooc_unclassified == 0
    with p.env.uow(readonly=True) as u:
        d2 = diagnostics(u, p.channel_id, p.branch_id, ooc_classifier=clf, cache=cache)
    assert clf.calls == 1 and d2.ooc_signals == d.ooc_signals


def test_ooc_classifier_unavailable(play_factory):
    """T-INS-12。"""
    p, _ = _ooc_play(play_factory)
    with p.env.uow(readonly=True) as u:
        d = diagnostics(u, p.channel_id, p.branch_id, ooc_classifier=FakeOoc(fail=True))
    assert d.ooc_signals == () and d.ooc_unclassified == 3
    with p.env.uow(readonly=True) as u:
        d0 = diagnostics(u, p.channel_id, p.branch_id)  # 未配置分类器
    assert d0.ooc_unclassified == 3


def test_compare_zero_model_calls(play_factory):
    """T-INS-05：组装层注入"调用即失败"的网关后 Compare / 诊断（无分类器）/ 死设定 / 提醒照常；网关计数为 0。"""
    testing = pytest.importorskip("fireside_llm.testing")
    counters = pytest.importorskip("fireside_llm.counters")
    p, _acts, b, _ = _forked(play_factory)
    token = counters.llm_call_count.set(0)
    testing.TestProviderControl.forbid_all_calls()
    try:
        with p.env.uow(readonly=True) as u:
            compare(u, p.channel_id, p.branch_id, b)
            diagnostics(u, p.channel_id, p.branch_id)
            dead_facts(u, p.world_id, p.branch_id)
        assert counters.llm_call_count.get() == 0
    finally:
        testing.TestProviderControl.reset()
        counters.llm_call_count.reset(token)
