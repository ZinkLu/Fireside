"""T-IMP-01/02/03/04/08/16/17：模组装载（新世界 / 合并 / 冲突 / bundle 素材）。"""

from __future__ import annotations

import copy
import io
import json
import zipfile

import pytest
from fireside_channel.application import channels as ch
from fireside_kernel.errors import DomainError
from fireside_kernel.triple import Triple
from fireside_rehearsal.application.cast import UowEntityProbe
from fireside_store.testing import make_env
from fireside_world.application import entities, facts, worlds
from fireside_world.application.queries import effective_facts_query

from fireside_import import accept_items, get_import, load_module, reject_items


def _load(env, doc, schema, **kw):
    with env.uow() as u:
        res = load_module(u, json.dumps(doc, ensure_ascii=False).encode("utf-8"), schema=schema, **kw)
        u.commit()
    return res


def test_round_trip_new_world(module_doc, schema):
    env, sd, doc = module_doc
    res = _load(env, doc, schema)
    assert res.job.status == "done" and res.world_id != sd.world_id
    with env.uow(readonly=True) as u:
        w = u.worlds.get(res.world_id)
        assert w.origin.kind == "imported" and w.origin.source_ref == "exp_roundtrip"
        new_facts = u.facts.by_world(res.world_id)
        assert len(new_facts) == len(doc["facts"])
        assert {f.provenance.import_source_id for f in new_facts} == {f["id"] for f in doc["facts"]}
        assert all(f.layer == "world" and f.provenance.author_role == "importer" for f in new_facts)
        assert all(f.id not in {x["id"] for x in doc["facts"]} for f in new_facts)  # id 已重映射
        # 守卫被"推出酒馆"后导出 → 新世界里李四仍在城南酒馆
        assert any(f.statement == "李四在城南酒馆" for f in effective_facts_query(u, res.world_id, None, None))
        assert u.terminations.for_facts([f.id for f in new_facts]) == []
        assert u.channels.list(world_id=res.world_id) == []
        n_events = u.execute(
            "SELECT COUNT(*) FROM events e JOIN channels c ON c.id=e.channel_id WHERE c.world_id=?", (res.world_id,)
        ).fetchone()[0]
        assert n_events == 0
        ents = u.entities.list(res.world_id)
        assert len(ents) == len(doc["entities"])
        secret = next(f for f in new_facts if f.knowledge.scope == "secret")
        assert all(k in {e.id for e in ents} for k in secret.knowledge.known_by) and secret.knowledge.known_by
        rel = next(f for f in new_facts if f.statement == "周衡与李四是宿敌")
        assert rel.structured and rel.structured.subject in {e.id for e in ents}
    with env.uow() as u:  # 开桌成功
        names = {e.name: e.id for e in u.entities.list(res.world_id)}
        ch.create_channel(
            u,
            UowEntityProbe(u),
            world_id=res.world_id,
            title="新桌",
            preset="screenwriter",
            seats=[ch.SeatSpec(entity_id=names["张三"])],
        )
        u.commit()
    res2 = _load(env, doc, schema)
    assert res2.world_id != res.world_id and res2.hint and res.world_id in res2.hint


def test_merge_is_idempotent(module_doc, schema):
    env, _, doc = module_doc
    with env.uow() as u:
        target = worlds.create_world(u, name="目标").id
        u.commit()
    first = _load(env, doc, schema, into_world_id=target)
    assert first.job.status == "done" and first.job.stats.facts_created == len(doc["facts"])
    with env.uow(readonly=True) as u:
        n = len(u.facts.by_world(target))
        n_ent = len(u.entities.list(target))
    second = _load(env, doc, schema, into_world_id=target)
    assert second.job.stats.facts_created == 0 and second.job.stats.entities_created == 0
    with env.uow(readonly=True) as u:
        assert len(u.facts.by_world(target)) == n and len(u.entities.list(target)) == n_ent
        view = get_import(u, second.job.id, kind="fact")
        assert view.items and all(i.status == "rejected" and i.reason == "duplicate" for i in view.items)


def test_merge_structural_conflict_then_accept(module_doc, schema):
    env, _, doc = module_doc
    with env.uow() as u:
        w = worlds.create_world(u, name="雾郡")
        li = entities.create_entity(u, w.id, kind="character", name="李四")
        fog = entities.create_entity(u, w.id, kind="place", name="雾郡")
        old = facts.create_handwritten_fact(
            u, w.id, statement="李四在雾郡", structured=Triple(subject=li.id, predicate="located_in", object=fog.id)
        )
        u.commit()
    res = _load(env, doc, schema, into_world_id=w.id)
    assert res.job.status == "proposed" and res.job.stats.items_conflicted == 1
    with env.uow(readonly=True) as u:
        assert {e.name for e in u.entities.list(w.id)} >= {"李四", "张三"}
        assert len([e for e in u.entities.list(w.id) if e.name == "李四"]) == 1  # 同名实体复用
        conflicted = get_import(u, res.job.id, status="conflicted").items
        assert len(conflicted) == 1 and conflicted[0].conflict.existing_fact_id == old.id
    with env.uow() as u:
        job = accept_items(u, res.job.id, [conflicted[0].id])
        u.commit()
    assert job.status == "done"
    with env.uow(readonly=True) as u:
        terms = u.terminations.for_facts([old.id])
        assert len(terms) == 1 and terms[0].cause == "revision" and terms[0].act_id is None
        eff = {f.statement for f in effective_facts_query(u, w.id, None, None)}
        assert "李四在城南酒馆" in eff and "李四在雾郡" not in eff


def test_merge_conflict_rejected_keeps_existing(module_doc, schema):
    env, _, doc = module_doc
    with env.uow() as u:
        w = worlds.create_world(u, name="雾郡")
        li = entities.create_entity(u, w.id, kind="character", name="李四")
        fog = entities.create_entity(u, w.id, kind="place", name="雾郡")
        facts.create_handwritten_fact(
            u, w.id, statement="李四在雾郡", structured=Triple(subject=li.id, predicate="located_in", object=fog.id)
        )
        u.commit()
    res = _load(env, doc, schema, into_world_id=w.id)
    with env.uow() as u:
        job = reject_items(u, res.job.id)
        u.commit()
    with env.uow(readonly=True) as u:
        items = get_import(u, res.job.id, status="rejected", kind="fact").items
        assert any(i.reason == "conflict_kept_existing" for i in items)
    assert job.status == "done"


def test_invalid_documents(module_doc, schema):
    env, _, doc = module_doc
    bad = copy.deepcopy(doc)
    bad["facts"][0]["presentation"] = "poster"
    with env.uow() as u, pytest.raises(DomainError) as ei:
        load_module(u, json.dumps(bad).encode(), schema=schema)
    assert ei.value.code.value == "E_IMPORT_INVALID" and ei.value.details["errors"][0]["path"].startswith("/facts/0")
    v2 = dict(doc, fireside_exchange="2.0")
    with env.uow() as u, pytest.raises(DomainError):
        load_module(u, json.dumps(v2).encode(), schema=schema)
    v17 = dict(doc, fireside_exchange="1.7", future_field={"x": 1})
    assert _load(env, v17, schema).job.status == "done"
    script = dict(doc, kind="script")
    with env.uow() as u, pytest.raises(DomainError):
        load_module(u, json.dumps(script).encode(), schema=schema)
    with env.uow() as u, pytest.raises(DomainError) as ei:
        load_module(u, b"{not json", schema=schema)
    assert ei.value.code.value == "E_IMPORT_INVALID"


def test_bundle_assets_restored_and_missing_counted(module_doc, schema):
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

    def restorer(uow, world_id, asset, data, *, import_job_id, id_remap):
        calls.append((asset["id"], data, id_remap.get(zhang["id"])))
        return None if data is None else "med_NEW"

    with env.uow() as u:
        res = load_module(u, buf.getvalue(), schema=schema, filename="m.zip", restorer=restorer)
        u.commit()
    assert res.job.stats.assets_restored == 1 and res.job.stats.assets_missing == 1
    assert calls[0][1] == b"WEBP" and calls[0][2] is not None and calls[1][1] is None
    with env.uow(readonly=True) as u:
        z = next(e for e in u.entities.list(res.world_id) if e.name == "张三")
        assert z.avatar_ref == "med_NEW"
    plain = _load(env, doc, schema)  # 纯 json：只有清单
    assert plain.job.stats.assets_missing == 2 and plain.job.status == "done"


def test_sample_world_loads(schema):
    from fireside_samples import load

    env = make_env()
    b = load("gray-harbor")
    res = _load(env, b.exchange, schema)
    with env.uow(readonly=True) as u:
        assert len(u.facts.by_world(res.world_id)) == len(b.exchange["facts"])
        assert all(
            f.structured is not None
            for f in u.facts.by_world(res.world_id)
            if f.statement != "黄铜钥匙能打开港务署档案房的门"
        )
