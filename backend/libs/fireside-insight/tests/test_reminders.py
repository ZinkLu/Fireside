"""AC-INS-01 / AC-INS-02、T-INS-16：事前 / 事后提醒与去重。

依赖 curation 仓储（``annotations.open_threads`` / ``candidates.list_for_act``）的异步 ORM 版本。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
from fireside_kernel.errors import ValidationError
from fireside_kernel.events import ReminderRaised
from fireside_kernel.triple import Triple

from fireside_insight import Reminder, ReminderService

if TYPE_CHECKING:
    from conftest import Play, PlayFactory


async def _setup(
    play_factory: PlayFactory, *, present: list[str] | None = None, direction: str = "继续"
) -> tuple[Play, str, str, str]:
    p = await play_factory()
    E = p.ents
    await p.advance(2)
    a3 = await p.open_act()
    await p.narrate(a3, "张三把黄铜钥匙收进怀里。")
    key_fact = await p.act_fact(a3, "张三有一把黄铜钥匙", Triple(subject=E["张三"], predicate="owns", object=E["钥匙"]))
    await p.commit(a3)
    await p.advance(3)
    a7 = await p.open_act()
    await p.narrate(a7, "旧账翻了出来。")
    rel = await p.act_fact(a7, "周衡与李四是宿敌", Triple(subject=E["周衡"], predicate="hostile_to", object=E["李四"]))
    await p.commit(a7)
    await p.advance(4)
    a12 = await p.open_act(present=present, direction=direction)
    return p, a12, key_fact, rel


async def _pre(p: Play, act: str) -> list[Reminder]:
    async with p.env.write() as u:
        return await (await p.env.load(ReminderService)).pre_act_reminders(act)


async def test_pre_act_relation_and_suspended_item(play_factory: PlayFactory) -> None:
    """T-INS-01。"""
    p, a12, key_fact, rel = await _setup(play_factory)
    rs = await _pre(p, a12)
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


async def test_pre_act_absent_but_named_in_direction(play_factory: PlayFactory) -> None:
    """T-INS-02：李四不在场，方向提到"李四"→ 仍提醒；不提则不提醒。"""
    p, a12, _k, rel = await _setup(play_factory, present=["张三", "周衡"], direction="让周衡提起李四的旧事")
    rs = await _pre(p, a12)
    assert [r.fact_ids for r in rs if r.kind == "co_presence_relation"] == [(rel,)]
    await p.set_act(a12, direction="让周衡沉默")
    rs = await _pre(p, a12)
    assert not [r for r in rs if r.kind == "co_presence_relation"]
    async with p.env.read() as u:
        assert not [
            r
            for r in await (await p.env.load(ReminderService)).list_reminders(a12, "pre")
            if r.kind == "co_presence_relation"
        ]


async def test_recompute_keeps_dismissed(play_factory: PlayFactory) -> None:
    """T-INS-16：dismiss 一条后改在场再重算 → 该条保持 dismissed；消失的 shown 项被删除；新增项 shown。"""
    p, a12, _k, _rel = await _setup(play_factory)
    rs = await _pre(p, a12)
    rel = next(r for r in rs if r.kind == "co_presence_relation")
    item = next(r for r in rs if r.kind == "suspended_item")
    async with p.env.write() as u:
        d = await (await p.env.load(ReminderService)).dismiss_reminder(rel.id)
    assert d.status == "dismissed"
    await p.set_act(a12, present=["周衡", "李四"])  # 张三离场 → 悬置物件提醒消失
    rs2 = await _pre(p, a12)
    kinds = {r.kind: r for r in rs2}
    assert kinds["co_presence_relation"].id == rel.id and kinds["co_presence_relation"].status == "dismissed"
    assert "suspended_item" not in kinds
    async with p.env.read() as u:
        assert await u.reminders.get(item.id) is None
    await p.set_act(a12, present=["张三", "周衡", "李四"])
    rs3 = await _pre(p, a12)
    again = next(r for r in rs3 if r.kind == "suspended_item")
    assert again.status == "shown" and again.id != item.id
    # 状态单向
    async with p.env.write() as u:
        used = await (await p.env.load(ReminderService)).use_reminder(again.id)
        assert used.status == "used"
        with pytest.raises(ValidationError):
            await (await p.env.load(ReminderService)).dismiss_reminder(again.id)
    async with p.env.read() as u:
        stored = await u.reminders.get(again.id)
        assert stored is not None and stored.status == "used"
        assert stored.text == again.text and stored.fact_ids == again.fact_ids


async def test_open_thread_reminder(play_factory: PlayFactory) -> None:
    Annotation = pytest.importorskip("fireside_curation.domain.annotation").Annotation
    p, a12, _k, _rel = await _setup(play_factory)
    async with p.env.read() as u:
        a5 = (await u.acts.lineage_ids(a12))[4]
    now = datetime(2026, 1, 1, tzinfo=UTC)
    async with p.env.write() as u:
        await u.annotations.add(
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
    rs = await _pre(p, a12)
    t = [r for r in rs if r.kind == "open_thread"]
    assert len(t) == 1 and t[0].annotation_id == "ann_test1" and "第五幕" in t[0].text and "那封信" in t[0].text


async def test_post_act_related_history(play_factory: PlayFactory) -> None:
    """T-INS-03：本幕提及钥匙，钥匙上次提及第三幕 → related_history 指向第三幕出生的设定。"""
    p, a12, key_fact, _rel = await _setup(play_factory)
    await p.narrate(a12, "桌上多了一把黄铜钥匙。")
    async with p.env.write() as u:
        rs = await (await p.env.load(ReminderService)).post_act_reminders(a12)
    hist = [r for r in rs if r.kind == "related_history"]
    key = [r for r in hist if p.ents["钥匙"] in r.entity_ids]
    assert len(key) == 1
    assert key[0].fact_ids == (key_fact,)
    assert "第三幕" in key[0].text and "八幕" in key[0].text and key[0].timing == "post"


async def test_post_act_from_candidates(play_factory: PlayFactory) -> None:
    cand_mod = pytest.importorskip("fireside_curation.domain.candidate")
    p, a12, key_fact, _rel = await _setup(play_factory)
    await p.narrate(a12, "风停了。")
    now = datetime(2026, 1, 1, tzinfo=UTC)
    async with p.env.write() as u:
        await u.candidates.add_many(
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
    async with p.env.write() as u:
        rs = await (await p.env.load(ReminderService)).post_act_reminders(a12)
    assert [r.fact_ids for r in rs if p.ents["钥匙"] in r.entity_ids] == [(key_fact,)]


def test_co_presence_world_birth_wording() -> None:
    """世界层出生的关系不拼成"世界设定定"。"""
    from fireside_insight.domain.templates import co_presence_text, where_text

    assert co_presence_text("owes", "阿蛮", "老钱", "维修费", where_text(None)) == "阿蛮欠老钱维修费，开局定。"
    assert co_presence_text("hostile_to", "周衡", "李四", None, where_text(7)).endswith("第七幕定。")
