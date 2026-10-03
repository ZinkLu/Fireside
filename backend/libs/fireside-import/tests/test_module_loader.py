"""T-IMP-01/02/03/04/08/16/17：模组装载（新世界 / 合并 / 冲突 / bundle 素材）。"""

from __future__ import annotations

import copy
import io
import json
import zipfile

import pytest
from fireside_channel.application import ChannelService, SeatSpec
from fireside_kernel.errors import DomainError
from fireside_kernel.triple import Triple
from fireside_rehearsal.application.cast import RepoEntityProbe
from fireside_store.orm.session import get_current_session
from fireside_store.testing import make_env
from sqlalchemy import text
from fireside_world.application import EntityService, FactService, WorldQueryService, WorldService

from fireside_import import ImportReviewService, ModuleLoaderService


async def _load(env, doc, **kw):
    async with env.write() as u:
        res = await (await env.load(ModuleLoaderService)).load_module(
            json.dumps(doc, ensure_ascii=False).encode("utf-8"), **kw
        )
    return res


async def test_round_trip_new_world(module_doc):
    env, sd, doc = module_doc
    res = await _load(env, doc)
    assert res.job.status == "done" and res.world_id != sd.world_id
    async with env.read() as u:
        w = await u.worlds.get(res.world_id)
        assert w.origin.kind == "imported" and w.origin.source_ref == "exp_roundtrip"
        new_facts = await u.facts.by_world(res.world_id)
        assert len(new_facts) == len(doc["facts"])
        assert {f.provenance.import_source_id for f in new_facts} == {f["id"] for f in doc["facts"]}
        assert all(f.layer == "world" and f.provenance.author_role == "importer" for f in new_facts)
        assert all(f.id not in {x["id"] for x in doc["facts"]} for f in new_facts)  # id 已重映射
        # 守卫被"推出酒馆"后导出 → 新世界里李四仍在城南酒馆
        assert any(
            f.statement == "李四在城南酒馆"
            for f in await (await env.load(WorldQueryService)).effective_facts_query(res.world_id, None, None)
        )
        assert await u.terminations.for_facts([f.id for f in new_facts]) == []
        assert await u.channels.list(world_id=res.world_id) == []
        n_events = (
            await get_current_session().execute(
                text("SELECT COUNT(*) FROM events e JOIN channels c ON c.id=e.channel_id WHERE c.world_id=:w"),
                {"w": res.world_id},
            )
        ).scalar_one()
        assert n_events == 0
        ents = await u.entities.list(res.world_id)
        assert len(ents) == len(doc["entities"])
        secret = next(f for f in new_facts if f.knowledge.scope == "secret")
        assert all(k in {e.id for e in ents} for k in secret.knowledge.known_by) and secret.knowledge.known_by
        rel = next(f for f in new_facts if f.statement == "周衡与李四是宿敌")
        assert rel.structured and rel.structured.subject in {e.id for e in ents}
    async with env.write() as u:  # 开桌成功
        names = {e.name: e.id for e in await u.entities.list(res.world_id)}
        await (await env.load(ChannelService)).create_channel(
            await env.load(RepoEntityProbe),
            world_id=res.world_id,
            title="新桌",
            preset="screenwriter",
            seats=[SeatSpec(entity_id=names["张三"])],
        )
    res2 = await _load(env, doc)
    assert res2.world_id != res.world_id and res2.hint and res.world_id in res2.hint


async def test_merge_is_idempotent(module_doc):
    env, _, doc = module_doc
    async with env.write() as u:
        target = (await (await env.load(WorldService)).create_world(name="目标")).id
    first = await _load(env, doc, into_world_id=target)
    assert first.job.status == "done" and first.job.stats.facts_created == len(doc["facts"])
    async with env.read() as u:
        n = len(await u.facts.by_world(target))
        n_ent = len(await u.entities.list(target))
    second = await _load(env, doc, into_world_id=target)
    assert second.job.stats.facts_created == 0 and second.job.stats.entities_created == 0
    async with env.read() as u:
        assert len(await u.facts.by_world(target)) == n and len(await u.entities.list(target)) == n_ent
        view = await (await env.load(ImportReviewService)).get_import(second.job.id, kind="fact")
        assert view.items and all(i.status == "rejected" and i.reason == "duplicate" for i in view.items)


async def test_merge_structural_conflict_then_accept(module_doc):
    env, _, doc = module_doc
    async with env.write() as u:
        w = await (await env.load(WorldService)).create_world(name="雾郡")
        li = await (await env.load(EntityService)).create_entity(w.id, kind="character", name="李四")
        fog = await (await env.load(EntityService)).create_entity(w.id, kind="place", name="雾郡")
        old = await (await env.load(FactService)).create_handwritten_fact(
            w.id, statement="李四在雾郡", structured=Triple(subject=li.id, predicate="located_in", object=fog.id)
        )
    res = await _load(env, doc, into_world_id=w.id)
    assert res.job.status == "proposed" and res.job.stats.items_conflicted == 1
    async with env.read() as u:
        assert {e.name for e in await u.entities.list(w.id)} >= {"李四", "张三"}
        assert len([e for e in await u.entities.list(w.id) if e.name == "李四"]) == 1  # 同名实体复用
        conflicted = (await (await env.load(ImportReviewService)).get_import(res.job.id, status="conflicted")).items
        assert len(conflicted) == 1 and conflicted[0].conflict.existing_fact_id == old.id
    async with env.write() as u:
        job = await (await env.load(ImportReviewService)).accept_items(res.job.id, [conflicted[0].id])
    assert job.status == "done"
    async with env.read() as u:
        terms = await u.terminations.for_facts([old.id])
        assert len(terms) == 1 and terms[0].cause == "revision" and terms[0].act_id is None
        eff = {f.statement for f in await (await env.load(WorldQueryService)).effective_facts_query(w.id, None, None)}
        assert "李四在城南酒馆" in eff and "李四在雾郡" not in eff


async def test_merge_conflict_rejected_keeps_existing(module_doc):
    env, _, doc = module_doc
    async with env.write() as u:
        w = await (await env.load(WorldService)).create_world(name="雾郡")
        li = await (await env.load(EntityService)).create_entity(w.id, kind="character", name="李四")
        fog = await (await env.load(EntityService)).create_entity(w.id, kind="place", name="雾郡")
        await (await env.load(FactService)).create_handwritten_fact(
            w.id, statement="李四在雾郡", structured=Triple(subject=li.id, predicate="located_in", object=fog.id)
        )
    res = await _load(env, doc, into_world_id=w.id)
    async with env.write() as u:
        job = await (await env.load(ImportReviewService)).reject_items(res.job.id)
    async with env.read() as u:
        items = (
            await (await env.load(ImportReviewService)).get_import(res.job.id, status="rejected", kind="fact")
        ).items
        assert any(i.reason == "conflict_kept_existing" for i in items)
    assert job.status == "done"


async def test_invalid_documents(module_doc):
    env, _, doc = module_doc
    bad = copy.deepcopy(doc)
    bad["facts"][0]["presentation"] = "poster"
    with pytest.raises(DomainError) as ei:
        async with env.write() as u:
            await (await env.load(ModuleLoaderService)).load_module(json.dumps(bad).encode())
    assert ei.value.code.value == "E_IMPORT_INVALID" and ei.value.details["errors"][0]["path"].startswith("/facts/0")
    v2 = dict(doc, fireside_exchange="2.0")
    with pytest.raises(DomainError):
        async with env.write() as u:
            await (await env.load(ModuleLoaderService)).load_module(json.dumps(v2).encode())
    v17 = dict(doc, fireside_exchange="1.7", future_field={"x": 1})
    assert (await _load(env, v17)).job.status == "done"
    script = dict(doc, kind="script")
    with pytest.raises(DomainError):
        async with env.write() as u:
            await (await env.load(ModuleLoaderService)).load_module(json.dumps(script).encode())
    with pytest.raises(DomainError) as ei:
        async with env.write() as u:
            await (await env.load(ModuleLoaderService)).load_module(b"{not json")
    assert ei.value.code.value == "E_IMPORT_INVALID"


async def test_bundle_assets_restored_and_missing_counted(module_doc):
    env, _, doc = module_doc
    sha_a, sha_b = "a" * 64, "b" * 64
    zhang = next(e for e in doc["entities"] if e["name"] == "张三")
    doc = copy.deepcopy(doc)
    doc["assets"] = [
        {
            "id": "med_a",
            "kind": "image",
            "role": "portrait",
            "mime": "image/webp",
            "sha256": sha_a,
            "filename": f"assets/{sha_a}.webp",
            "provenance": {"kind": "generated", "model": "m"},
            "bindings": [{"target_kind": "entity", "target_id": zhang["id"], "slot": "portrait", "sort_order": 0}],
        },
        {
            "id": "med_b",
            "kind": "image",
            "mime": "image/png",
            "sha256": sha_b,
            "filename": f"assets/{sha_b}.png",
            "provenance": {"kind": "uploaded"},
            "bindings": [],
        },
    ]
    next(e for e in doc["entities"] if e["id"] == zhang["id"])["avatar"] = "med_a"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("document.json", json.dumps(doc, ensure_ascii=False))
        zf.writestr(f"assets/{sha_a}.webp", b"WEBP")
    calls = []

    async def restorer(world_id, asset, data, *, import_job_id, id_remap):
        calls.append((asset["id"], data, id_remap.get(zhang["id"])))
        return None if data is None else "med_NEW"

    async with env.write() as u:
        res = await (await env.load(ModuleLoaderService)).load_module(
            buf.getvalue(), filename="m.zip", restorer=restorer
        )
    assert res.job.stats.assets_restored == 1 and res.job.stats.assets_missing == 1
    assert calls[0][1] == b"WEBP" and calls[0][2] is not None and calls[1][1] is None
    async with env.read() as u:
        z = next(e for e in await u.entities.list(res.world_id) if e.name == "张三")
        assert z.avatar_ref == "med_NEW"
    plain = await _load(env, doc)  # 纯 json：只有清单
    assert plain.job.stats.assets_missing == 2 and plain.job.status == "done"


async def test_sample_world_loads(env):
    from fireside_samples import load

    b = await load("gray-harbor")
    res = await _load(env, b.exchange)
    async with env.read() as u:
        assert len(await u.facts.by_world(res.world_id)) == len(b.exchange["facts"])
        assert all(
            f.structured is not None
            for f in await u.facts.by_world(res.world_id)
            if f.statement != "黄铜钥匙能打开港务署档案房的门"
        )
