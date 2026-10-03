"""T-EXP-01/02/03/04/05/18：两种投影与 schema。"""

from __future__ import annotations

import copy
from dataclasses import replace

from fireside_channel.domain.model import Author, Content, Event, SubChannel
from fireside_export import (
    ExportOptions,
    ExportProjectionService,
    compose_tree,
    build_module_document,
    build_script_document,
    validate_exchange,
)
from fireside_store.testing import make_env, seed
from fireside_timeline.application import TimelineService
from fireside_world.application import FactService, WorldService

T0 = None


async def _module(env, world_id, **opt):
    proj = await env.load(ExportProjectionService)
    async with env.read() as u:
        mi = await proj.gather_module(world_id)
        return build_module_document(mi, export_id="exp_test", options=ExportOptions(**opt), generated_at=u.clock.now())


async def _script(env, branch_id, **opt):
    proj = await env.load(ExportProjectionService)
    async with env.read() as u:
        si = await proj.gather_script(branch_id)
        return si, build_script_document(
            si, export_id="exp_test", options=ExportOptions(**opt), generated_at=u.clock.now()
        )


async def test_module_birth_values_ignore_event_and_resolution_terminations(played):
    p = played
    doc = await _module(p.env, p.sd.world_id)
    assert validate_exchange(doc) == []
    ids = {f["id"] for f in doc["facts"]}
    # 李四在城南酒馆：被 event 终止 → 模组里仍在；宿敌：被 resolution 终止 → 仍在
    assert p.sd.fact_ids["位置"] in ids and p.sd.fact_ids["宿敌"] in ids
    assert p.channel_fact not in ids  # channel 层不进模组
    assert all(f["layer"] == "world" for f in doc["facts"])
    assert all("terminated_at_depth" not in f for f in doc["facts"])
    for key in ("acts", "channel", "branch", "seats", "annotations"):
        assert key not in doc
    secret = next(f for f in doc["facts"] if f["id"] == p.sd.fact_ids["名单"])
    assert secret["presentation"] == "gm_notes" and secret["knowledge"]["scope"] == "secret"


async def test_module_respects_revision_and_retract(played):
    p = played
    facts = await p.env.load(FactService)
    async with p.env.write():
        new = await facts.revise_fact(p.sd.fact_ids["钥匙"], statement="张三有两把黄铜钥匙")
        await facts.retract_fact(p.sd.fact_ids["名单"])
    ids = {f["id"] for f in (await _module(p.env, p.sd.world_id))["facts"]}
    assert new.id in ids and p.sd.fact_ids["钥匙"] not in ids and p.sd.fact_ids["名单"] not in ids


async def test_script_projection_layers_order_and_termination_depth(played):
    p = played
    si, doc = await _script(p.env, p.sd.branch_id)
    assert validate_exchange(doc) == []
    assert [a["depth"] for a in doc["acts"]] == [1, 2]
    a1 = doc["acts"][0]
    seqs = [e["seq"] for e in a1["events"]]
    assert seqs == sorted(seqs)
    scopes = {e["id"]: e["scope"] for e in a1["events"]}
    assert scopes[p.events["narr"]] == "main"
    assert scopes[p.events["private"]] == "private"
    assert scopes[p.events["director"]] == "director"
    deg = next(e for e in a1["events"] if e["id"] == p.events["degraded"])
    assert deg["kind"] == "degraded_summary" and deg["scope"] == "main"
    # 受众只列角色实体；驱动席不列
    priv = next(e for e in a1["events"] if e["id"] == p.events["private"])
    assert set(priv["audience"]) == {p.sd.entity_ids["李四"], p.sd.entity_ids["周衡"]}
    narr = next(e for e in a1["events"] if e["id"] == p.events["narr"])
    assert narr["author"] == {"kind": "driver"}
    assert len(narr["audience"]) == 3
    # 终止深度
    fmap = {f["id"]: f for f in doc["facts"]}
    assert fmap[p.sd.fact_ids["宿敌"]]["terminated_at_depth"] == 2
    assert p.sd.fact_ids["位置"] not in fmap  # 第一幕即终止：在血统上从未生效
    assert fmap[p.channel_fact]["terminated_at_depth"] is None
    assert a1["summary"]["candidates_adopted"] == [p.channel_fact]
    assert a1["usage"]["tokens_in"] == 100
    assert doc["branch"]["is_canon"] is True
    assert {s["occupant_kind"] for s in doc["seats"]} == {"driver", "agent"}
    assert a1["scene"]["place"] == "城南酒馆"


async def test_script_options_hide_private_director_usage(played):
    p = played
    _, doc = await _script(
        p.env, p.sd.branch_id, reveal_private_scenes=False, include_author_notes=False, include_usage=False
    )
    a1 = doc["acts"][0]
    scopes = {e["scope"] for e in a1["events"]}
    assert "private" not in scopes and "director" not in scopes
    assert any(e["kind"] == "degraded_summary" for e in a1["events"])
    assert a1["direction"] is None and a1["summary"] is None and a1["usage"] is None
    assert validate_exchange(doc) == []


async def test_ooc_only_with_option(played):
    p = played
    si, _ = await _script(p.env, p.sd.branch_id)
    sub = SubChannel(
        id="sub_ooc",
        channel_id=p.sd.channel_id,
        act_id=p.act1,
        kind="ooc",
        member_seat_ids=tuple(p.sd.seat_ids.values()),
        created_at=si.world.created_at,
    )
    ooc = Event(
        id="evt_ooc",
        channel_id=p.sd.channel_id,
        sub_channel_id="sub_ooc",
        act_id=p.act1,
        seq=99,
        kind="ooc",
        author=Author.seat(p.sd.seat_ids["张三"]),
        content=Content(text="我去倒杯水"),
        audience_seat_ids=tuple(p.sd.seat_ids.values()),
        created_at=si.world.created_at,
    )
    si2 = replace(si, events=[*si.events, ooc], sub_channels=[*si.sub_channels, sub])
    now = si.world.created_at
    off = build_script_document(si2, export_id="exp_x", options=ExportOptions(), generated_at=now)
    on = build_script_document(si2, export_id="exp_x", options=ExportOptions(include_ooc=True), generated_at=now)
    assert "evt_ooc" not in {e["id"] for e in off["acts"][0]["events"]}
    assert "evt_ooc" in {e["id"] for e in on["acts"][0]["events"]}


async def test_schema_rejects_broken_documents(played):
    p = played
    doc = await _module(p.env, p.sd.world_id)
    bad = copy.deepcopy(doc)
    bad["facts"][0]["layer"] = "galaxy"
    errs = validate_exchange(bad)
    assert errs and errs[0].json_path.startswith("/facts/0")
    bad2 = copy.deepcopy(doc)
    bad2["facts"][0]["layer"] = "channel"  # 模组只允许世界层
    assert validate_exchange(bad2)
    bad3 = copy.deepcopy(doc)
    bad3["acts"] = []
    assert validate_exchange(bad3)
    bad4 = copy.deepcopy(doc)
    del bad4["entities"]
    assert any(e.json_path == "/" for e in validate_exchange(bad4))
    assert validate_exchange([1, 2])


async def test_sample_world_passes_schema():
    from fireside_samples import load

    bundle = await load("gray-harbor")
    assert validate_exchange(bundle.exchange) == []


async def test_empty_world_and_branch_are_valid(env):
    async with env.write():
        w = await (await env.load(WorldService)).create_world(name="空")
    doc = await _module(env, w.id)
    assert validate_exchange(doc) == [] and doc["facts"] == [] and doc["entities"] == []
    sd = await seed(env)  # 首幕只是草稿 → 剧本 acts 为空
    _, sdoc = await _script(env, sd.branch_id)
    assert sdoc["acts"] == [] and validate_exchange(sdoc) == []
    assert all(f["layer"] == "world" for f in sdoc["facts"])


async def test_draft_not_exported(played):
    p = played
    tl = await p.env.load(TimelineService)
    async with p.env.write():
        await tl.open_draft(p.sd.branch_id)
    _, doc = await _script(p.env, p.sd.branch_id)
    assert len(doc["acts"]) == 2


async def test_script_settings_split_known_by_from_author_only(played):
    """部分角色知道的设定注明谁知道；只有谁都不知道的秘密才归"只有作者知道"。"""
    p = played
    _, doc = await _script(p.env, p.sd.branch_id)
    doc = copy.deepcopy(doc)
    f1, f2 = doc["facts"][0], doc["facts"][1]
    f1.update(presentation="gm_notes", knowledge={"scope": "secret", "known_by": [p.sd.entity_ids["李四"]]})
    f2.update(presentation="gm_notes", knowledge={"scope": "secret", "known_by": []})
    tree = compose_tree(doc, ExportOptions())
    facts = next(sec for sec in tree.sections if sec.heading == "设定")
    by_heading = {c.heading: [b.text for b in c.blocks] for c in facts.children}
    [known] = by_heading["只有部分角色知道的设定"]
    assert known.startswith(f1["statement"]) and known.endswith("（李四知道）")
    [author_only] = by_heading["只有作者知道的设定"]
    assert author_only.startswith(f2["statement"]) and "知道）" not in author_only
