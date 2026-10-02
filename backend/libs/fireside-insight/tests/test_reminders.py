"""AC-INS-01 / AC-INS-02、T-INS-16：事前 / 事后提醒与去重。"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fireside_kernel.events import ReminderRaised
from fireside_kernel.triple import Triple

from fireside_insight import (
    dismiss_reminder,
    list_reminders,
    post_act_reminders,
    pre_act_reminders,
    use_reminder,
)


def _setup(play_factory, *, present=None, direction="继续"):
    p = play_factory()
    E = p.ents
    p.advance(2)
    a3 = p.open_act()
    p.narrate(a3, "张三把黄铜钥匙收进怀里。")
    key_fact = p.act_fact(a3, "张三有一把黄铜钥匙", Triple(subject=E["张三"], predicate="owns", object=E["钥匙"]))
    p.commit(a3)
    p.advance(3)
    a7 = p.open_act()
    p.narrate(a7, "旧账翻了出来。")
    rel = p.act_fact(a7, "周衡与李四是宿敌", Triple(subject=E["周衡"], predicate="hostile_to", object=E["李四"]))
    p.commit(a7)
    p.advance(4)
    a12 = p.open_act(present=present, direction=direction)
    return p, a12, key_fact, rel


def _pre(p, act):
    with p.env.uow() as u:
        out = pre_act_reminders(u, act)
        u.commit()
    return out


def test_pre_act_relation_and_suspended_item(play_factory):
    """T-INS-01。"""
    p, a12, key_fact, rel = _setup(play_factory)
    rs = _pre(p, a12)
    by_kind = {r.kind: r for r in rs}
    assert set(by_kind) == {"co_presence_relation", "suspended_item"}
    r = by_kind["co_presence_relation"]
    assert "第七幕" in r.text and r.fact_ids == (rel,)
    assert set(r.entity_ids) == {p.ents["周衡"], p.ents["李四"]}
    s = by_kind["suspended_item"]
    assert s.fact_ids == (key_fact,) and "黄铜钥匙" in s.text and "第三幕" in s.text and "九幕" in s.text
    assert all(r.status == "shown" and r.timing == "pre" for r in rs)
    raised = [e for e in p.env.events if isinstance(e, ReminderRaised)]
    assert len(raised) == 2


def test_pre_act_absent_but_named_in_direction(play_factory):
    """T-INS-02：李四不在场，方向提到"李四"→ 仍提醒；不提则不提醒。"""
    p, a12, _k, rel = _setup(play_factory, present=["张三", "周衡"], direction="让周衡提起李四的旧事")
    rs = _pre(p, a12)
    assert [r.fact_ids for r in rs if r.kind == "co_presence_relation"] == [(rel,)]
    p.set_act(a12, direction="让周衡沉默")
    rs = _pre(p, a12)
    assert not [r for r in rs if r.kind == "co_presence_relation"]
    with p.env.uow(readonly=True) as u:
        assert not [r for r in list_reminders(u, a12, "pre") if r.kind == "co_presence_relation"]


def test_recompute_keeps_dismissed(play_factory):
    """T-INS-16：dismiss 一条后改在场再重算 → 该条保持 dismissed；消失的 shown 项被删除；新增项 shown。"""
    p, a12, _k, _rel = _setup(play_factory)
    rs = _pre(p, a12)
    rel = next(r for r in rs if r.kind == "co_presence_relation")
    item = next(r for r in rs if r.kind == "suspended_item")
    with p.env.uow() as u:
        d = dismiss_reminder(u, rel.id)
        u.commit()
    assert d.status == "dismissed"
    p.set_act(a12, present=["周衡", "李四"])  # 张三离场 → 悬置物件提醒消失
    rs2 = _pre(p, a12)
    kinds = {r.kind: r for r in rs2}
    assert kinds["co_presence_relation"].id == rel.id and kinds["co_presence_relation"].status == "dismissed"
    assert "suspended_item" not in kinds
    with p.env.uow(readonly=True) as u:
        assert u.reminders.get(item.id) is None
    p.set_act(a12, present=["张三", "周衡", "李四"])
    rs3 = _pre(p, a12)
    again = next(r for r in rs3 if r.kind == "suspended_item")
    assert again.status == "shown" and again.id != item.id
    # 状态单向
    with p.env.uow() as u:
        used = use_reminder(u, again.id)
        assert used.status == "used"
        with pytest.raises(Exception):
            dismiss_reminder(u, again.id)


def test_open_thread_reminder(play_factory):
    Annotation = pytest.importorskip("fireside_curation.domain.annotation").Annotation
    p, a12, _k, _rel = _setup(play_factory)
    with p.env.uow(readonly=True) as u:
        a5 = u.acts.lineage_ids(a12)[4]
    now = datetime(2026, 1, 1, tzinfo=UTC)
    with p.env.uow() as u:
        u.annotations.add(
            Annotation(
                id="ann_test1",
                channel_id=p.channel_id,
                act_id=a5,
                kind="thread",
                text="那封信是谁寄的",
                created_at=now,
                updated_at=now,
            )
        )
        u.commit()
    rs = _pre(p, a12)
    t = [r for r in rs if r.kind == "open_thread"]
    assert len(t) == 1 and t[0].annotation_id == "ann_test1" and "第五幕" in t[0].text and "那封信" in t[0].text


def test_post_act_related_history(play_factory):
    """T-INS-03：本幕提及钥匙，钥匙上次提及第三幕 → related_history 指向第三幕出生的设定。"""
    p, a12, key_fact, _rel = _setup(play_factory)
    p.narrate(a12, "桌上多了一把黄铜钥匙。")
    with p.env.uow() as u:
        rs = post_act_reminders(u, a12)
        u.commit()
    hist = [r for r in rs if r.kind == "related_history"]
    key = [r for r in hist if p.ents["钥匙"] in r.entity_ids]
    assert len(key) == 1
    assert key[0].fact_ids == (key_fact,)
    assert "第三幕" in key[0].text and "八幕" in key[0].text and key[0].timing == "post"


def test_post_act_from_candidates(play_factory):
    cand_mod = pytest.importorskip("fireside_curation.domain.candidate")
    p, a12, key_fact, _rel = _setup(play_factory)
    p.narrate(a12, "风停了。")
    now = datetime(2026, 1, 1, tzinfo=UTC)
    with p.env.uow() as u:
        u.candidates.add_many(
            [
                cand_mod.FactCandidate(
                    id="cnd_test1",
                    act_id=a12,
                    channel_id=p.channel_id,
                    world_id=p.world_id,
                    statement="黄铜钥匙被留在了桌上",
                    author_role="driver",
                    default_layer="channel",
                    created_at=now,
                )
            ]
        )
        u.commit()
    with p.env.uow() as u:
        rs = post_act_reminders(u, a12)
        u.commit()
    assert [r.fact_ids for r in rs if p.ents["钥匙"] in r.entity_ids] == [(key_fact,)]
