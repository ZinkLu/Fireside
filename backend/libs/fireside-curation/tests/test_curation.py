"""curation 集成测试（08-curation.md §7：AC-CUR-01…08 与前置 / 幂等 / 清理 / 事件）。"""

from __future__ import annotations

import pytest

import fireside_curation as cur
from fireside_curation.application import (
    AnnotationService,
    CandidateRegisterService,
    CurationFactService,
    CurationQueryService,
    DecisionService,
    MaterializeService,
)
from fireside_channel.application import ChannelEventService
from fireside_channel.domain.model import Author, Content
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.events import (
    ActOpened,
    CandidateDecided,
    ConflictResolved,
    FactCreated,
    FactTerminated,
)
from fireside_kernel.triple import Triple
from fireside_rehearsal.application import RepoCastProvider
from fireside_store.orm.session import close_current_session
from fireside_store.testing import make_env, seed
from fireside_timeline.application import TimelineService
from fireside_world.application import EntityService, WorldQueryService
from fireside_world.domain.model import Knowledge


async def say(e, s, seat_name, text, act_id=None, structured=None):
    return (
        await (await e.load(ChannelEventService)).append_event(
            await e.load(RepoCastProvider),
            channel_id=s.channel_id,
            act_id=act_id or s.act_id,
            kind="speech",
            author=Author.seat(s.seat_ids[seat_name]),
            content=Content(text=text, structured=structured),
        )
    ).id


async def narrate(e, s, text, act_id=None):
    return (
        await (await e.load(ChannelEventService)).append_event(
            await e.load(RepoCastProvider),
            channel_id=s.channel_id,
            act_id=act_id or s.act_id,
            kind="narration",
            author=Author.driver(),
            content=Content(text=text),
        )
    ).id


async def system(e, s, text, act_id=None):
    return (
        await (await e.load(ChannelEventService)).append_event(
            await e.load(RepoCastProvider),
            channel_id=s.channel_id,
            act_id=act_id or s.act_id,
            kind="system",
            author=Author.system(),
            content=Content(text=text),
        )
    ).id


async def commit(e, act_id):
    await (await e.load(TimelineService)).commit_check(act_id)
    m = await (await e.load(MaterializeService)).materialize_adopted(act_id)
    await (await e.load(TimelineService)).commit_apply(act_id)
    return m


class Exploding:
    async def judge(self, candidate, existing, *, attribution):
        raise AssertionError("judge must not be called")

    async def similar_facts(self, *a, **k):
        raise AssertionError("retrieval must not be called")


@pytest.fixture
async def env(tmp_path):
    e = await make_env(tmp_path)
    try:
        s = await seed(e)
        yield e, s
    finally:
        await close_current_session()
        await e.container.dispose()
        await e.db.dispose()


async def _place(e, s, name):
    async with e.write() as u:
        eid = (await (await e.load(EntityService)).create_entity(s.world_id, kind="place", name=name)).id
    return eid


async def _register(e, s, drafts, **kw):
    async with e.write() as u:
        out = await (await e.load(CandidateRegisterService)).register_candidates(s.act_id, drafts, **kw)
    return out


# ------------------------------------------------------------------ AC-CUR-01
async def test_register_rejects_bad_evidence_and_derives_provenance(env):
    e, s = env
    async with e.write() as u:
        e1 = await say(e, s, "张三", "我哥死在矿上")
        e2 = await narrate(e, s, "钟楼的钟停在三点")
        e3 = await system(e, s, "（系统提示）")
    out = await _register(
        e,
        s,
        [
            cur.CandidateDraft(statement="张三的哥哥死于矿难", gate1_reason="约束后续", source_event_ids=(e1,)),
            cur.CandidateDraft(statement="钟楼的钟停在三点", source_event_ids=(e2,)),
            cur.CandidateDraft(statement="只有系统", source_event_ids=(e3,)),
            cur.CandidateDraft(statement="没有出处", source_event_ids=()),
            cur.CandidateDraft(statement="出处不存在", source_event_ids=("evt_nope",)),
            cur.CandidateDraft(statement="混合", source_event_ids=(e1, e2)),
        ],
        semantic_enabled=False,
        judge=Exploding(),
        retrieval=Exploding(),
    )
    assert [c.statement for c in out] == ["张三的哥哥死于矿难", "钟楼的钟停在三点", "混合"]
    seat_c, drv_c, mixed = out
    assert (seat_c.author_role, seat_c.default_layer) == ("seat", "channel")
    assert set(seat_c.default_known_by) == {s.entity_ids[n] for n in ("张三", "李四", "周衡")}
    assert (drv_c.author_role, drv_c.default_layer) == ("driver", "world")
    assert (mixed.author_role, mixed.default_layer) == ("seat", "channel")
    assert all(c.status == "pending" for c in out)
    async with e.write() as u:
        assert [c.id for c in await u.candidates.list_for_act(s.act_id)] == [c.id for c in out]


async def test_evidence_from_other_act_is_dropped(env):
    e, s = env
    async with e.write() as u:
        e1 = await say(e, s, "张三", "第一幕的话")
        await commit(e, s.act_id)
        a2 = await (await e.load(TimelineService)).open_draft(s.branch_id)
        await u.act_records.save(
            (await u.act_records.get(s.act_id)).__class__(act_id=a2.id, present_seat_ids=tuple(s.seat_ids.values()))
        )
        out = await (await e.load(CandidateRegisterService)).register_candidates(
            a2.id, [cur.CandidateDraft(statement="x", source_event_ids=(e1,))]
        )
        assert out == []


# ------------------------------------------------------------------ AC-CUR-02
async def test_draft_adopt_then_commit_materializes(env):
    e, s = env
    async with e.write() as u:
        e1 = await narrate(e, s, "雾郡封城了")
        e2 = await say(e, s, "李四", "我其实怕水")
    c_drv, c_seat = await _register(
        e,
        s,
        [
            cur.CandidateDraft(statement="雾郡封城", source_event_ids=(e1,)),
            cur.CandidateDraft(statement="李四怕水", source_event_ids=(e2,)),
        ],
    )
    async with e.write() as u:
        r1 = await (await e.load(DecisionService)).adopt(c_drv.id)
        r2 = await (await e.load(DecisionService)).adopt(c_seat.id)
        assert r1.draft_act_id is None and not r1.draft_opened
        assert r1.candidate.decision.layer == "world" and r1.candidate.decision.knowledge.scope == "common"
        assert r2.candidate.decision.layer == "channel" and r2.candidate.decision.presentation == "gm_notes"
        m = await commit(e, s.act_id)
    assert len(m.facts) == 2
    f1, f2 = m.facts
    assert f1.born_act_id == s.act_id and f1.layer == "world" and f1.provenance.kind == "driver"
    assert f2.layer == "channel" and f2.channel_id == s.channel_id and f2.provenance.kind == "adopted"
    assert f2.provenance.source_candidate_id == c_seat.id and f2.provenance.source_event_ids == (e2,)
    assert f2.knowledge.scope == "secret"
    async with e.write() as u:
        assert (await u.candidates.get(c_seat.id)).materialized_fact_id == f2.id
        with pytest.raises(DomainError) as ei:
            await (await e.load(DecisionService)).adopt(c_seat.id)
        assert ei.value.code == ErrorCode.E_CANDIDATE_DECIDED


async def test_late_adopt_opens_tidy_draft(env):
    e, s = env
    async with e.write() as u:
        e1 = await say(e, s, "周衡", "我在码头有个仓库")
    (c,) = await _register(e, s, [cur.CandidateDraft(statement="周衡在码头有仓库", source_event_ids=(e1,))])
    async with e.write() as u:
        await commit(e, s.act_id)
    e.events.clear()
    async with e.write() as u:
        r = await (await e.load(DecisionService)).adopt(
            c.id, layer="world", knowledge=Knowledge(scope="secret", known_by=(s.entity_ids["周衡"],))
        )
    assert r.draft_opened and r.draft_act_id
    opened = [x for x in e.events if isinstance(x, ActOpened)]
    assert opened and opened[0].reason == "tidy" and opened[0].act_id == r.draft_act_id
    # 再次 adopt 改层：复用同一整理草稿
    async with e.write() as u:
        r2 = await (await e.load(DecisionService)).adopt(c.id, layer="channel")
        assert r2.draft_act_id == r.draft_act_id and not r2.draft_opened
        m = await commit(e, r.draft_act_id)
    (f,) = m.facts
    assert f.born_act_id == r.draft_act_id and f.layer == "channel"


# ------------------------------------------------------------------ AC-CUR-03
async def test_structural_conflict_and_duplicate_registered(env):
    e, s = env
    out_place = await _place(e, s, "城外")
    li, tavern = s.entity_ids["李四"], s.entity_ids["酒馆"]
    async with e.write() as u:
        e1 = await say(e, s, "李四", "我在城外")
    c1, c2 = await _register(
        e,
        s,
        [
            cur.CandidateDraft(
                statement="李四在城外",
                source_event_ids=(e1,),
                structured=Triple(subject=li, predicate="located_in", object=out_place),
            ),
            cur.CandidateDraft(
                statement="李四在城南酒馆",
                source_event_ids=(e1,),
                structured=Triple(subject=li, predicate="located_in", object=tavern),
            ),
        ],
        judge=Exploding(),
        retrieval=Exploding(),
    )
    assert c1.status == "conflicted" and len(c1.conflict_ids) == 1
    assert c2.status == "pending" and c2.duplicate_of_fact_id == s.fact_ids["位置"] and not c2.conflict_ids
    async with e.write() as u:
        (k,) = await (await e.load(CurationQueryService)).list_conflicts(s.channel_id)
        assert k.kind == "structural" and k.existing_fact_id == s.fact_ids["位置"] and k.candidate_id == c1.id
        assert await u.conflicts.open_for_lineage(s.channel_id, [s.act_id]) == [k.id]
        assert [x.id for x in await u.conflicts.list_for_act(s.act_id)] == [k.id]
        with pytest.raises(DomainError) as ei:
            await (await e.load(DecisionService)).adopt(c1.id)
        assert ei.value.code == ErrorCode.E_VALIDATION


# ------------------------------------------------------------------ AC-CUR-04
class Judge:
    def __init__(self, verdicts):
        self.verdicts = verdicts
        self.calls = 0

    async def judge(self, candidate, existing, *, attribution):
        self.calls += 1
        return self.verdicts(candidate, existing)


async def test_semantic_detection_toggle_and_hallucination_guard(env):
    e, s = env
    async with e.write() as u:
        e1 = await say(e, s, "周衡", "我和李四是老朋友")
    rival = s.fact_ids["宿敌"]
    j = Judge(lambda c, ex: [cur.SemanticVerdict(existing_fact_id=rival, reason="宿敌与老朋友相抵")])
    (c,) = await _register(
        e,
        s,
        [cur.CandidateDraft(statement="周衡与李四是老朋友", source_event_ids=(e1,))],
        semantic_enabled=True,
        judge=j,
    )
    assert j.calls == 1 and c.status == "conflicted"
    async with e.write() as u:
        (k,) = await (await e.load(CurationQueryService)).list_conflicts(s.channel_id)
        assert k.kind == "semantic" and k.note == "宿敌与老朋友相抵" and k.existing_fact_id == rival
    # 关
    (c2,) = await _register(
        e,
        s,
        [cur.CandidateDraft(statement="又一条", source_event_ids=(e1,))],
        semantic_enabled=False,
        judge=Exploding(),
    )
    assert c2.status == "pending"

    class OnlyOne:
        async def similar_facts(self, world_id, text, k, ids):
            return [s.fact_ids["钥匙"]]

    j2 = Judge(lambda c, ex: [cur.SemanticVerdict(existing_fact_id=rival, reason="幻觉")])
    (c3,) = await _register(
        e,
        s,
        [cur.CandidateDraft(statement="第三条", source_event_ids=(e1,))],
        semantic_enabled=True,
        judge=j2,
        retrieval=OnlyOne(),
    )
    assert j2.calls == 1 and c3.status == "pending"


# ------------------------------------------------------------------ AC-CUR-05
async def _conflicted(e, s):
    out_place = await _place(e, s, "城外")
    async with e.write() as u:
        e1 = await say(e, s, "李四", "我在城外")
    (c,) = await _register(
        e,
        s,
        [
            cur.CandidateDraft(
                statement="李四在城外",
                source_event_ids=(e1,),
                structured=Triple(subject=s.entity_ids["李四"], predicate="located_in", object=out_place),
            )
        ],
    )
    return c, c.conflict_ids[0]


async def test_resolve_take_new_terminates_existing_at_commit(env):
    e, s = env
    c, kid = await _conflicted(e, s)
    async with e.write() as u:
        r = await (await e.load(DecisionService)).resolve(kid, "take_new")
        assert r.candidate.status == "adopted" and r.conflict.status == "resolved"
        assert r.conflict.materialize_in_act_id == s.act_id
        with pytest.raises(DomainError) as ei:
            await (await e.load(DecisionService)).resolve(kid, "keep_existing")
        assert ei.value.code == ErrorCode.E_CONFLICT_RESOLVED
        m = await commit(e, s.act_id)
    assert len(m.facts) == 1 and len(m.terminations) == 1
    t = m.terminations[0]
    assert t.fact_id == s.fact_ids["位置"] and t.act_id == s.act_id and t.cause == "resolution" and t.cause_ref == kid
    async with e.write() as u:
        eff = {
            f.id
            for f in await (await e.load(WorldQueryService)).effective_facts_query(s.world_id, s.channel_id, s.act_id)
        }
        assert m.facts[0].id in eff and s.fact_ids["位置"] not in eff


@pytest.mark.parametrize("choice", ["keep_existing", "both_as_claim"])
async def test_resolve_keep_or_claim_discards_candidate(env, choice):
    e, s = env
    c, kid = await _conflicted(e, s)
    async with e.write() as u:
        r = await (await e.load(DecisionService)).resolve(kid, choice)
        assert r.candidate.status == "discarded"
        m = await commit(e, s.act_id)
    assert m.facts == [] and m.terminations == []
    async with e.write() as u:
        assert await u.events.get(c.source_event_ids[0]) is not None  # 原事件仍在


async def test_both_hold_only_for_semantic(env):
    e, s = env
    c, kid = await _conflicted(e, s)
    async with e.write() as u:
        with pytest.raises(DomainError) as ei:
            await (await e.load(DecisionService)).resolve(kid, "both_hold")
        assert ei.value.code == ErrorCode.E_VALIDATION
    async with e.write() as u:
        e1 = await say(e, s, "周衡", "我和李四是老朋友")
    j = Judge(lambda cand, ex: [cur.SemanticVerdict(existing_fact_id=s.fact_ids["宿敌"], reason="r")])
    (c2,) = await _register(
        e, s, [cur.CandidateDraft(statement="老朋友", source_event_ids=(e1,))], semantic_enabled=True, judge=j
    )
    async with e.write() as u:
        r = await (await e.load(DecisionService)).resolve(c2.conflict_ids[0], "both_hold")
        assert r.candidate.status == "adopted"
        await (await e.load(DecisionService)).discard(c.id)
        m = await commit(e, s.act_id)
    assert len(m.facts) == 1 and m.terminations == []


# ------------------------------------------------------------------ AC-CUR-06 / 07
async def _channel_fact_on_side_branch(e, s):
    """正传第一幕定稿；从它开出番外 B，在 B 的第二幕采纳一条 channel 层设定并定稿。"""
    async with e.write() as u:
        await commit(e, s.act_id)
        b = await (await e.load(TimelineService)).branch_from(s.act_id, name="番外")
        a2 = await (await e.load(TimelineService)).open_draft(b.id)
        rec = await u.act_records.get(s.act_id)
        await u.act_records.save(rec.__class__(act_id=a2.id, present_seat_ids=rec.present_seat_ids))
        e1 = await say(e, s, "张三", "我把钥匙扔进了河里", act_id=a2.id)
        (c,) = await (await e.load(CandidateRegisterService)).register_candidates(
            a2.id, [cur.CandidateDraft(statement="钥匙在河底", source_event_ids=(e1,))]
        )
        await (await e.load(DecisionService)).adopt(c.id)
        (f,) = (await commit(e, a2.id)).facts
    return b.id, a2.id, f


async def test_pick_opens_tidy_draft_when_needed(env):
    e, s = env
    b_id, a2, f = await _channel_fact_on_side_branch(e, s)
    async with e.write() as u:
        r = await (await e.load(CurationFactService)).pick(f.id, s.branch_id)
        assert r.draft_opened and r.fact.born_act_id == r.draft_act_id
        assert r.fact.provenance.kind == "picked" and r.fact.provenance.source_fact_id == f.id
        assert r.fact.layer == "channel"
        # 已在该线上 → E_VALIDATION
        with pytest.raises(DomainError) as ei:
            await (await e.load(CurationFactService)).pick(r.fact.id, s.branch_id)
        assert ei.value.code == ErrorCode.E_VALIDATION
        with pytest.raises(DomainError):
            await (await e.load(CurationFactService)).pick(f.id, b_id)  # 同线
        with pytest.raises(DomainError):
            await (await e.load(CurationFactService)).pick(s.fact_ids["宿敌"], s.branch_id)  # 世界层


async def test_pick_into_existing_draft(env):
    e, s = env
    _, _, f = await _channel_fact_on_side_branch(e, s)
    async with e.write() as u:
        d = await (await e.load(TimelineService)).open_draft(s.branch_id)
        r = await (await e.load(CurationFactService)).pick(f.id, s.branch_id)
        assert not r.draft_opened and r.draft_act_id == d.id


async def test_promote(env):
    e, s = env
    b_id, a2, f = await _channel_fact_on_side_branch(e, s)
    async with e.write() as u:
        g = await (await e.load(CurationFactService)).promote(f.id)
        assert g.layer == "world" and g.channel_id is None and g.born_act_id == f.born_act_id
        assert g.provenance.kind == "promoted" and g.provenance.source_fact_id == f.id
        ts = await u.terminations.for_facts([f.id])
        assert len(ts) == 1 and ts[0].act_id is None and ts[0].cause == "retract" and ts[0].note == "promoted"
        eff = {
            x.id for x in await (await e.load(WorldQueryService)).effective_facts_query(s.world_id, s.channel_id, a2)
        }
        assert g.id in eff and f.id not in eff
        canon = {
            x.id
            for x in await (await e.load(WorldQueryService)).effective_facts_query(s.world_id, s.channel_id, s.act_id)
        }
        assert g.id in canon
        with pytest.raises(DomainError) as ei:
            await (await e.load(CurationFactService)).promote(s.fact_ids["宿敌"])
        assert ei.value.code == ErrorCode.E_FACT_NOT_CHANNEL_LAYER


async def test_revise_and_retract_wrappers(env):
    e, s = env
    async with e.write() as u:
        new = await (await e.load(CurationFactService)).revise(s.fact_ids["宿敌"], statement="周衡与李四曾是宿敌")
        assert new.revision_of == s.fact_ids["宿敌"]
        t = await (await e.load(CurationFactService)).retract(s.fact_ids["钥匙"], note="不要了")
        assert t.act_id is None and t.cause == "retract"


# ------------------------------------------------------------------ 前置 / 幂等
async def test_contradictory_adopted_candidates_block_commit(env):
    e, s = env
    p1, p2 = await _place(e, s, "北门"), await _place(e, s, "南门")
    zh = s.entity_ids["张三"]
    async with e.write() as u:
        e1 = await say(e, s, "张三", "我在北门")
        e2 = await say(e, s, "张三", "我在南门")
    c1, c2 = await _register(
        e,
        s,
        [
            cur.CandidateDraft(
                statement="张三在北门",
                source_event_ids=(e1,),
                structured=Triple(subject=zh, predicate="located_in", object=p1),
            ),
            cur.CandidateDraft(
                statement="张三在南门",
                source_event_ids=(e2,),
                structured=Triple(subject=zh, predicate="located_in", object=p2),
            ),
        ],
    )
    assert c1.status == c2.status == "pending"
    async with e.write() as u:
        await (await e.load(DecisionService)).adopt(c1.id)
        await (await e.load(DecisionService)).adopt(c2.id)
        with pytest.raises(DomainError) as ei:
            await commit(e, s.act_id)
        assert ei.value.code == ErrorCode.E_VALIDATION and ei.value.details["pairs"] == [[c1.id, c2.id]]


async def test_materialize_is_idempotent(env):
    e, s = env
    c, kid = await _conflicted(e, s)
    async with e.write() as u:
        await (await e.load(DecisionService)).resolve(kid, "take_new")
        m1 = await (await e.load(MaterializeService)).materialize_adopted(s.act_id)
        m2 = await (await e.load(MaterializeService)).materialize_adopted(s.act_id)
        assert len(m1.facts) == 1 and len(m1.terminations) == 1
        assert m2.facts == [] and m2.terminations == []
        assert len(await u.facts.born_in([s.act_id])) == 1
        assert len(await u.terminations.at_act(s.act_id)) == 1


# ------------------------------------------------------------------ 清理
async def test_clear_redo_keeps_picked_and_resets_late_adoptions(env):
    e, s = env
    b_id, a2, f = await _channel_fact_on_side_branch(e, s)
    # 正传第一幕上的一条候选，迟采纳挂到正传新草稿
    async with e.write() as u:
        d = await (await e.load(TimelineService)).open_draft(s.branch_id)
        rec = await u.act_records.get(s.act_id)
        await u.act_records.save(rec.__class__(act_id=d.id, present_seat_ids=rec.present_seat_ids))
        picked = (await (await e.load(CurationFactService)).pick(f.id, s.branch_id)).fact
        e1 = await say(e, s, "李四", "我在草稿里说的话", act_id=d.id)
        (own,) = await (await e.load(CandidateRegisterService)).register_candidates(
            d.id, [cur.CandidateDraft(statement="本幕候选", source_event_ids=(e1,))]
        )
    # 让第一幕有一条候选（第一幕已定稿 → 直接写库模拟历史候选）
    async with e.write() as u:
        cand = own.__class__(**{**own.__dict__, "id": "cnd_hist", "act_id": s.act_id})
        await u.candidates.add_many([cand])
        r = await (await e.load(DecisionService)).adopt("cnd_hist")
        assert r.draft_act_id == d.id and not r.draft_opened
        await (await e.load(MaterializeService)).clear_act_decisions(d.id, keep_picked=True)
        assert await u.candidates.list_for_act(d.id) == []
        h = await u.candidates.get("cnd_hist")
        assert h.status == "pending" and h.decision is None
        assert await u.facts.get(picked.id) is not None
        await (await e.load(MaterializeService)).clear_act_decisions(d.id, keep_picked=False)
        assert await u.facts.get(picked.id) is None


# ------------------------------------------------------------------ 事件
async def test_events_dispatched_after_commit_only(env):
    e, s = env
    c, kid = await _conflicted(e, s)
    e.events.clear()

    class Rollback(Exception):
        pass

    with pytest.raises(Rollback):
        async with e.write() as u:
            await (await e.load(DecisionService)).resolve(kid, "take_new")
            raise Rollback  # 未提交 → 回滚
    assert e.events == []
    async with e.write() as u:
        await (await e.load(DecisionService)).resolve(kid, "take_new")
        await commit(e, s.act_id)
    names = [type(x).__name__ for x in e.events]
    assert names.index("ConflictResolved") < names.index("CandidateDecided") < names.index("FactCreated")
    assert any(isinstance(x, FactTerminated) for x in e.events)
    assert any(isinstance(x, ConflictResolved) and x.choice == "take_new" for x in e.events)
    assert any(isinstance(x, CandidateDecided) and x.status == "adopted" for x in e.events)
    assert any(isinstance(x, FactCreated) for x in e.events)


# ------------------------------------------------------------------ 批注
async def test_annotations_crud_and_isolation(env):
    e, s = env
    async with e.write() as u:
        a = await (await e.load(AnnotationService)).create_annotation(
            s.act_id,
            kind="thread",
            text="钥匙的来历还没交代",
            refs=cur.AnnotationRefs(fact_ids=(s.fact_ids["钥匙"],)),
        )
        n = await (await e.load(AnnotationService)).create_annotation(s.act_id, kind="note", text="节奏偏慢")
        assert [x.id for x in await u.annotations.open_threads(s.channel_id)] == [a.id]
        assert {x.id for x in await u.annotations.for_acts(s.channel_id, [s.act_id])} == {a.id, n.id}
        a2 = await (await e.load(AnnotationService)).update_annotation(a.id, resolved_act_id=s.act_id)
        assert a2.status == "resolved" and a2.resolved_act_id == s.act_id
        assert await u.annotations.open_threads(s.channel_id) == []
        assert [
            x.id for x in await (await e.load(AnnotationService)).list_annotations(s.channel_id, status="open")
        ] == [n.id]
        assert [
            x.id for x in await (await e.load(AnnotationService)).list_annotations(s.channel_id, kind="thread")
        ] == [a.id]
        with pytest.raises(DomainError):
            await (await e.load(AnnotationService)).create_annotation(s.act_id, kind="bogus", text="x")
        # INV-4：批注不进世界真值
        eff = await (await e.load(WorldQueryService)).effective_facts_query(s.world_id, s.channel_id, s.act_id)
        assert all("钥匙的来历" not in f.statement for f in eff)
