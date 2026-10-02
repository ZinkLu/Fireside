"""AC-MEM-04（Segment 断言）、AC-MEM-05（装填降级顺序）、检索排序、缓存键。"""

from __future__ import annotations

import pytest
from fireside_kernel.triple import Triple

from fireside_memory import (
    Budget,
    DistillKey,
    EventView,
    FactView,
    MemoryBlock,
    MixedSegmentError,
    MonologueKey,
    Segment,
    fill_budget,
    rank_known_facts,
    segmentize,
)


def ev(i, act="act_1", sub=None, text=None, seq=None):
    return EventView(
        id=f"evt_{act}_{i}",
        act_id=act,
        seq=seq or i,
        kind="speech",
        text=text or f"话{i}",
        sub_channel_id=sub,
        speaker="张三",
    )


def _async(fn):
    async def run(arg):
        return fn(arg)

    return run


def test_mixed_sub_channels_rejected():
    """AC-MEM-04。"""
    with pytest.raises(MixedSegmentError):
        Segment(act_id="act_1", sub_channel_id="sub_a", events=(ev(1, sub="sub_a"), ev(2, sub="sub_b")))
    with pytest.raises(MixedSegmentError):
        Segment(act_id="act_1", sub_channel_id=None, events=(ev(1), ev(2, act="act_2")))
    with pytest.raises(MixedSegmentError):
        Segment(act_id="act_1", sub_channel_id=None, events=())


def test_segmentize_groups_and_orders():
    events = [ev(1, act="act_2"), ev(2, act="act_2", sub="s"), ev(1, act="act_1"), ev(3, act="act_2")]
    segs = segmentize(events, ["act_1", "act_2"])
    assert [(s.act_id, s.sub_channel_id, len(s.events)) for s in segs] == [
        ("act_1", None, 1),
        ("act_2", None, 2),
        ("act_2", "s", 1),
    ]


def test_keys_contain_act_and_draft_hash():
    seg = Segment(act_id="act_1", sub_channel_id=None, events=(ev(1),))
    k_draft = DistillKey.for_segment(seg, model_id="m", prompt_version="v1", act_is_draft=True)
    k_commit = DistillKey.for_segment(seg, model_id="m", prompt_version="v1", act_is_draft=False)
    assert "act_1" in k_draft.to_str() and "main" in k_draft.to_str()
    assert k_draft.to_str() != k_commit.to_str()
    seg2 = Segment(act_id="act_1", sub_channel_id=None, events=(ev(1, text="改过的话"),))
    assert (
        DistillKey.for_segment(seg2, model_id="m", prompt_version="v1", act_is_draft=True).to_str() != k_draft.to_str()
    )
    mk = MonologueKey(distill=k_commit, entity_id="ent_a", model_id="m2", prompt_version="v1").to_str()
    assert mk.startswith("monologue|") and "ent_a" in mk and k_commit.to_str() in mk


def test_rank_own_first_then_score_then_id():
    me = "ent_me"
    facts = [
        FactView(id="fct_c", statement="c", structured=None),
        FactView(id="fct_b", statement="b", structured=None),
        FactView(
            id="fct_own_old",
            statement="o1",
            structured=Triple(subject=me, predicate="owns", object="ent_x"),
            born_depth=1,
        ),
        FactView(
            id="fct_own_new",
            statement="o2",
            structured=Triple(subject="ent_y", predicate="owes", object=me),
            born_depth=4,
        ),
        FactView(id="fct_a", statement="a", structured=None),
    ]
    ranked = rank_known_facts(facts, me, {"fct_c": 0.9, "fct_b": 0.5, "fct_a": 0.5})
    assert [f.id for f in ranked] == ["fct_own_new", "fct_own_old", "fct_c", "fct_a", "fct_b"]


ORDER = ["far_compacted", "far_dropped", "near_distilled", "near_compacted", "facts_truncated", "memory_dropped"]


def _blocks():
    out = []
    for i in range(6):
        out.append(
            MemoryBlock(
                act_id=f"act_{i}",
                act_depth=i + 1,
                scope_label="公开",
                text="独" * 100 + "。",
                form="monologue",
                distilled="蒸" * 50 + "。",
            )
        )
    return out


async def test_budget_degradation_order():
    """AC-MEM-05：窗口逐步缩小，降级按 a→b→c；当前幕原文始终完整。"""
    me = "ent_me"
    facts = [
        FactView(id=f"fct_own{i}", statement="自" * 20, structured=Triple(subject=me, predicate="owns", object="ent_x"))
        for i in range(2)
    ]
    facts += [FactView(id=f"fct_o{i}", statement="他" * 20) for i in range(4)]
    recent = [ev(i, act="act_cur", text="现" * 30) for i in range(1, 4)]
    compacts = []

    async def compact(bs):
        compacts.append(len(bs))
        return MemoryBlock(
            act_id=bs[0].act_id,
            act_depth=bs[0].act_depth,
            scope_label="回忆",
            text="压" * 10,
            form="compacted",
            last_act_id=bs[-1].act_id,
            last_act_depth=bs[-1].act_depth,
        )

    seen_max = -1
    seen_steps: set[str] = set()
    for window in range(2000, 150, -10):
        r = await fill_budget(
            profile_text="档案",
            facts=facts,
            own_fact_ids=frozenset({"fct_own0", "fct_own1"}),
            beliefs=["信念"],
            recent=recent,
            blocks=_blocks(),
            budget=Budget(model_id="m", context_window=window, reserve_for_output=0, facts_share=0.5),
            count=len,
            compact=compact,
        )
        steps = [s for s in r.truncated if s in ORDER]
        idx = [ORDER.index(s) for s in steps]
        assert idx == sorted(idx), (window, r.truncated)
        assert r.recent == tuple(recent), window  # 当前幕原文不截断
        assert {"fct_own0", "fct_own1"} <= {f.id for f in r.known_facts} or window < 200
        if idx:
            assert max(idx) >= seen_max - 1  # 窗口越小，降级走得越远（允许 a 内部的取舍）
            seen_max = max(seen_max, max(idx))
        seen_steps |= set(steps)
        if window >= 1000:
            assert r.truncated == ()
    assert {"far_compacted", "near_distilled", "near_compacted", "facts_truncated"} <= seen_steps
    assert compacts  # 远段确实被压缩过


async def test_budget_far_first_before_near():
    """刚好超出一点时只动远段，近段独白保持原样。"""
    blocks = _blocks()
    full = sum(len(b.as_text()) for b in blocks)
    r = await fill_budget(
        profile_text="",
        facts=[],
        own_fact_ids=frozenset(),
        beliefs=[],
        recent=[],
        blocks=blocks,
        budget=Budget(model_id="m", context_window=full - 50, reserve_for_output=0),
        count=len,
        compact=_async(
            lambda bs: MemoryBlock(
                act_id=bs[0].act_id, act_depth=bs[0].act_depth, scope_label="回忆", text="压", form="compacted"
            )
        ),
    )
    assert r.truncated == ("far_compacted",)
    assert [b.form for b in r.blocks[-3:]] == ["monologue"] * 3
    assert r.blocks[0].form == "compacted"


async def test_current_act_compacted_when_alone_too_big():
    recent = [ev(i, act="act_cur", text="现" * 50) for i in range(1, 6)]
    r = await fill_budget(
        profile_text="",
        facts=[],
        own_fact_ids=frozenset(),
        beliefs=[],
        recent=recent,
        blocks=[],
        budget=Budget(model_id="m", context_window=200, reserve_for_output=0),
        count=len,
        compact=_async(lambda bs: bs[0]),
        compact_current=_async(
            lambda es: MemoryBlock(act_id="act_cur", act_depth=1, scope_label="本幕稍早", text="早", form="compacted")
        ),
    )
    assert "current_act_compacted" in r.truncated
    assert r.recent == tuple(recent[-len(r.recent) :]) and len(r.recent) < 5
