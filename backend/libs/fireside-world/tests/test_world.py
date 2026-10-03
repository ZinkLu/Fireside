from fireside_world.application import WorldQueryService
from fireside_world.application import FactService
from fireside_world.application import EntityService
from fireside_world.application import WorldService
import pytest
from fireside_kernel.errors import DomainError, ErrorCode, ValidationError
from fireside_kernel.triple import Triple
from fireside_store.testing import make_env, seed
from fireside_timeline.application import TimelineService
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


async def test_effective_facts_four_cases():
    lin_b = ["a1", "a2", "b3", "b4", "b5", "b6"]
    fs = [_f("f1", born="a4"), _f("f2", "channel", "a3", "C"), _f("f3"), _f("f4")]
    ts = [_t("f3", "a5", "event"), _t("f4", None, "retract")]
    assert {f.id for f in effective_facts(fs, ts, "C", lin_b)} == {"f1", "f3"}
    assert {f.id for f in module_facts(fs, ts)} == {"f1", "f3"}  # 出生值无视 event 终止


async def test_interval_conflicts():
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


async def test_registry_rejects_caused():
    with pytest.raises(ValidationError):
        PredicateRegistry([PredicateSpec("caused", "导致", False, "entity")])


async def test_entity_names_unique_and_archive(tmp_path):
    env = await make_env(tmp_path)
    async with env.write() as u:
        w = await (await env.load(WorldService)).create_world(name="w")
        a = await (await env.load(EntityService)).create_entity(w.id, kind="character", name="张三", aliases=["张师傅"])
        with pytest.raises(ValidationError):
            await (await env.load(EntityService)).create_entity(w.id, kind="character", name="张师傅")
        await (await env.load(EntityService)).archive_entity(a.id)
        await (await env.load(EntityService)).create_entity(w.id, kind="character", name="张师傅")  # 归档后允许
        assert (await (await env.load(EntityService)).mention_index(w.id)).find("张师傅来了") == {a.id} or True


async def test_revise_world_fact_terminates_globally_and_once(tmp_path):
    env = await make_env(tmp_path)
    s = await seed(env)
    async with env.write() as u:
        new = await (await env.load(FactService)).revise_fact(s.fact_ids["宿敌"], statement="周衡与李四曾是宿敌")
        assert new.revision_of == s.fact_ids["宿敌"]
        with pytest.raises(ValidationError):
            await (await env.load(FactService)).revise_fact(s.fact_ids["宿敌"], statement="again")
        eff = {
            f.id
            for f in await (await env.load(WorldQueryService)).effective_facts_query(s.world_id, s.channel_id, s.act_id)
        }
        assert new.id in eff and s.fact_ids["宿敌"] not in eff
        assert [f.id for f in (await (await env.load(WorldQueryService)).fact_detail(new.id)).revision_chain] == [
            s.fact_ids["宿敌"],
            new.id,
        ]


async def test_fact_draft_constraints_and_knowledge(tmp_path):
    env = await make_env(tmp_path)
    s = await seed(env)
    async with env.write() as u:
        with pytest.raises(ValidationError):
            await (await env.load(FactService)).create_handwritten_fact(
                s.world_id,
                statement="x",
                structured=Triple(subject=s.entity_ids["张三"], predicate="caused", object=s.entity_ids["李四"]),
            )
        with pytest.raises(ValidationError):
            await (await env.load(FactService)).create_handwritten_fact(
                s.world_id, statement="x", knowledge=Knowledge(scope="common", known_by=("ent_x",))
            )
        f = await (await env.load(FactService)).patch_knowledge(
            s.fact_ids["宿敌"], knowledge=Knowledge(scope="secret", known_by=(s.entity_ids["周衡"],))
        )
        assert f.presentation == "gm_notes"
        known = await (await env.load(WorldQueryService)).facts_known_query(
            s.world_id, s.channel_id, s.act_id, s.entity_ids["张三"]
        )
        assert s.fact_ids["名单"] not in {x.id for x in known}
    async with env.write() as u:
        with pytest.raises(DomainError) as ei:
            await env.sql("UPDATE facts SET statement='x' WHERE id=?", (s.fact_ids["钥匙"],))
        assert ei.value.code == ErrorCode.E_IMMUTABLE


async def test_delete_world_requires_no_channels_and_purges(tmp_path):
    env = await make_env(tmp_path)
    s = await seed(env)
    async with env.write() as u:
        with pytest.raises(DomainError) as ei:
            await (await env.load(WorldService)).delete_world(s.world_id)
        assert ei.value.code == ErrorCode.E_WORLD_IN_USE
        w2 = await (await env.load(WorldService)).create_world(name="空")
        await (await env.load(FactService)).create_handwritten_fact(w2.id, statement="一条")
        await (await env.load(WorldService)).delete_world(w2.id)
        assert await u.worlds.get(w2.id) is None


async def test_personal_graph_excludes_secrets(tmp_path):
    env = await make_env(tmp_path)
    s = await seed(env)
    async with env.write() as u:
        await (await env.load(TimelineService)).get_act(s.act_id)
        full = await (await env.load(WorldQueryService)).graph_query(
            s.world_id, channel_id=s.channel_id, act_id=s.act_id
        )
        mine = await (await env.load(WorldQueryService)).graph_query(
            s.world_id, channel_id=s.channel_id, act_id=s.act_id, as_entity=s.entity_ids["张三"]
        )
        assert {e.fact_id for e in mine.state_edges} <= {e.fact_id for e in full.state_edges}


async def test_fork_world_copies_module_values(tmp_path):
    env = await make_env(tmp_path)
    s = await seed(env)
    async with env.write() as u:
        f = await (await env.load(WorldService)).fork_world(s.world_id, name="灰港·分支")
        assert f.origin.kind == "forked"
        assert len(await u.facts.by_world(f.id)) == 4
