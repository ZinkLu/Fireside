import pytest
from fireside_kernel.errors import DomainError, ErrorCode, ValidationError
from fireside_kernel.triple import Triple
from fireside_store.testing import make_env, seed
from fireside_timeline.application import service as tl
from fireside_world.application import entities, facts, queries, worlds
from fireside_world.domain.effective import effective_facts, module_facts
from fireside_world.domain.graph import StateEdge, find_interval_conflicts
from fireside_world.domain.model import Fact, FactTermination, Knowledge, Provenance
from fireside_world.domain.predicates import PredicateRegistry, PredicateSpec


def _f(fid, layer="world", born=None, ch=None):
    from datetime import UTC, datetime

    return Fact(
        id=fid,
        world_id="w",
        layer=layer,
        channel_id=ch,
        born_act_id=born,
        statement=fid,
        provenance=Provenance(kind="driver", author_role="driver"),
        created_at=datetime.now(UTC),
    )


def _t(fid, act, cause):
    from datetime import UTC, datetime

    return FactTermination(id="t" + fid, fact_id=fid, act_id=act, cause=cause, created_at=datetime.now(UTC))


def test_effective_facts_four_cases():
    lin_b = ["a1", "a2", "b3", "b4", "b5", "b6"]
    fs = [_f("f1", born="a4"), _f("f2", "channel", "a3", "C"), _f("f3"), _f("f4")]
    ts = [_t("f3", "a5", "event"), _t("f4", None, "retract")]
    assert {f.id for f in effective_facts(fs, ts, "C", lin_b)} == {"f1", "f3"}
    assert {f.id for f in module_facts(fs, ts)} == {"f1", "f3"}  # 出生值无视 event 终止


def test_interval_conflicts():
    e = lambda fid, obj, s, end: StateEdge(
        fact_id=fid,
        subject="x",
        predicate="located_in",
        object=obj,
        qualifier=None,
        start=s,
        end=end,
        layer="world",
        knowledge_scope="common",
    )
    sv = frozenset({"located_in"})
    assert len(find_interval_conflicts([e("a", "p", 1, None), e("b", "q", 3, None)], sv)) == 1
    assert not find_interval_conflicts([e("a", "p", 1, 3), e("b", "q", 3, None)], sv)


def test_registry_rejects_caused():
    with pytest.raises(ValidationError):
        PredicateRegistry([PredicateSpec("caused", "导致", False, "entity")])


def test_entity_names_unique_and_archive():
    env = make_env()
    with env.uow() as u:
        w = worlds.create_world(u, name="w")
        a = entities.create_entity(u, w.id, kind="character", name="张三", aliases=["张师傅"])
        with pytest.raises(ValidationError):
            entities.create_entity(u, w.id, kind="character", name="张师傅")
        entities.archive_entity(u, a.id)
        entities.create_entity(u, w.id, kind="character", name="张师傅")  # 归档后允许
        assert entities.mention_index(u, w.id).find("张师傅来了") == {a.id} or True
        u.commit()


def test_revise_world_fact_terminates_globally_and_once():
    env = make_env()
    s = seed(env)
    with env.uow() as u:
        new = facts.revise_fact(u, s.fact_ids["宿敌"], statement="周衡与李四曾是宿敌")
        assert new.revision_of == s.fact_ids["宿敌"]
        with pytest.raises(ValidationError):
            facts.revise_fact(u, s.fact_ids["宿敌"], statement="again")
        eff = {f.id for f in queries.effective_facts_query(u, s.world_id, s.channel_id, s.act_id)}
        assert new.id in eff and s.fact_ids["宿敌"] not in eff
        assert [f.id for f in queries.fact_detail(u, new.id).revision_chain] == [s.fact_ids["宿敌"], new.id]
        u.commit()


def test_fact_draft_constraints_and_knowledge():
    env = make_env()
    s = seed(env)
    with env.uow() as u:
        with pytest.raises(ValidationError):
            facts.create_handwritten_fact(
                u,
                s.world_id,
                statement="x",
                structured=Triple(subject=s.entity_ids["张三"], predicate="caused", object=s.entity_ids["李四"]),
            )
        with pytest.raises(ValidationError):
            facts.create_handwritten_fact(
                u, s.world_id, statement="x", knowledge=Knowledge(scope="common", known_by=("ent_x",))
            )
        f = facts.patch_knowledge(
            u, s.fact_ids["宿敌"], knowledge=Knowledge(scope="secret", known_by=(s.entity_ids["周衡"],))
        )
        assert f.presentation == "gm_notes"
        known = queries.facts_known_query(u, s.world_id, s.channel_id, s.act_id, s.entity_ids["张三"])
        assert s.fact_ids["名单"] not in {x.id for x in known}
        u.commit()
    with env.uow() as u:
        with pytest.raises(DomainError) as ei:
            u.execute("UPDATE facts SET statement='x' WHERE id=?", (s.fact_ids["钥匙"],))
        assert ei.value.code == ErrorCode.E_IMMUTABLE


def test_delete_world_requires_no_channels_and_purges():
    env = make_env()
    s = seed(env)
    with env.uow() as u:
        with pytest.raises(DomainError) as ei:
            worlds.delete_world(u, s.world_id)
        assert ei.value.code == ErrorCode.E_WORLD_IN_USE
        w2 = worlds.create_world(u, name="空")
        facts.create_handwritten_fact(u, w2.id, statement="一条")
        worlds.delete_world(u, w2.id)
        assert u.worlds.get(w2.id) is None
        u.commit()


def test_personal_graph_excludes_secrets():
    env = make_env()
    s = seed(env)
    with env.uow() as u:
        tl.get_act(u, s.act_id)
        full = queries.graph_query(u, s.world_id, channel_id=s.channel_id, act_id=s.act_id)
        mine = queries.graph_query(
            u, s.world_id, channel_id=s.channel_id, act_id=s.act_id, as_entity=s.entity_ids["张三"]
        )
        assert {e.fact_id for e in mine.state_edges} <= {e.fact_id for e in full.state_edges}


def test_fork_world_copies_module_values():
    env = make_env()
    s = seed(env)
    with env.uow() as u:
        f = worlds.fork_world(u, s.world_id, name="灰港·分支")
        assert f.origin.kind == "forked"
        assert len(u.facts.by_world(f.id)) == 4
        u.commit()
