"""AC-MED-03 / 04 / 09，T-MED-10：绑定组合、可见性（属性式随机测试）、定稿幕绑定、槽位回退链。"""

from __future__ import annotations

import random

import pytest

from fireside_kernel.errors import DomainError, ErrorCode
from fireside_media import MediaView
from fireside_timeline.application.service import TimelineService
from fireside_timeline.domain.model import Scene
from fireside_world.domain.model import Knowledge

from media_helpers import fetch_all, make_world, png_bytes, wav_bytes


async def _asset(w, data=None, **kw):
    async with w.env.write() as u:
        a = (await w.assets.upload_asset(world_id=w.s.world_id, data=data or png_bytes(), **kw)).asset
    return a


async def test_slot_rules_and_single_slot_replacement(tmp_path):  # AC-MED-03
    w = await make_world(tmp_path)
    s = w.s
    img1, img2 = await _asset(w, png_bytes((1, 1, 1))), await _asset(w, png_bytes((2, 2, 2)))
    async with w.env.write() as u:
        bad = [
            ({"kind": "world", "id": s.world_id}, "scene"),
            ({"kind": "act", "id": s.act_id}, "cover"),
            ({"kind": "entity", "id": s.entity_ids["张三"]}, "scene"),  # 场景图只挂地点
            ({"kind": "fact", "id": s.fact_ids["钥匙"]}, "gallery"),
            ({"kind": "world", "id": s.world_id}, "illustration"),
        ]
        for target, slot in bad:
            with pytest.raises(DomainError) as e:
                await w.bindings.bind(asset_id=img1.id, target=target, slot=slot)
            assert e.value.code == ErrorCode.E_VALIDATION, (target, slot)
        with pytest.raises(DomainError) as e:
            await w.bindings.bind(
                asset_id=img1.id,
                target={"kind": "fact", "id": s.fact_ids["钥匙"]},
                slot="illustration",
                knowledge={"scope": "common"},
            )
        assert e.value.code == ErrorCode.E_VALIDATION
        with pytest.raises(DomainError) as e:  # 他世界 / 非人物知晓者
            await w.bindings.bind(
                asset_id=img1.id,
                target=f"act:{s.act_id}",
                slot="scene",
                knowledge={"scope": "secret", "known_by": [s.entity_ids["酒馆"]]},
            )
        assert e.value.code == ErrorCode.E_VALIDATION
        with pytest.raises(DomainError) as e:  # 音频槽位放图片
            await w.bindings.bind(asset_id=img1.id, target=f"act:{s.act_id}", slot="bgm")
        assert e.value.code == ErrorCode.E_VALIDATION
        r1 = await w.bindings.bind(asset_id=img1.id, target=f"act:{s.act_id}", slot="scene")
        assert r1.replaced is None and r1.binding.knowledge == Knowledge(scope="common")
        r2 = await w.bindings.bind(asset_id=img2.id, target=f"act:{s.act_id}", slot="scene")
        assert r2.replaced is not None and r2.replaced.id == r1.binding.id
        ill = await w.bindings.bind(asset_id=img1.id, target=f"fact:{s.fact_ids['钥匙']}", slot="illustration")
        assert ill.binding.knowledge is None
    evs = [e for e in w.env.events if e.name == "binding.changed"]
    assert (evs[1].old_binding_id, evs[1].new_binding_id) == (r1.binding.id, r2.binding.id)
    async with w.env.read() as u:
        assert [b.asset_id for b in await w.bindings.bindings_for(f"act:{s.act_id}")] == [img2.id]
        with pytest.raises(DomainError):
            await w.bindings.patch_binding_knowledge(ill.binding.id, {"scope": "common"})


async def test_bind_committed_act_does_not_touch_acts(tmp_path):  # AC-MED-09
    w = await make_world(tmp_path)
    async with w.env.write() as u:
        await (await w.env.load(TimelineService)).commit_apply(w.s.act_id)

    async def snap():
        return await fetch_all("SELECT * FROM acts ORDER BY id"), await fetch_all("SELECT * FROM events ORDER BY id")

    before = await snap()
    a = await _asset(w)
    au = await _asset(w, wav_bytes())
    async with w.env.write() as u:
        await w.bindings.bind(asset_id=a.id, target=f"act:{w.s.act_id}", slot="scene")
        await w.bindings.bind(asset_id=au.id, target=f"act:{w.s.act_id}", slot="bgm")
    async with w.env.read() as u:
        assert await snap() == before
        assert await u.acts.status_of(w.s.act_id) == "committed"


@pytest.mark.parametrize("seed_value", [20261002, 1, 7, 42, 99])
async def test_visibility_property(tmp_path, seed_value):  # AC-MED-04 / V-1e
    w = await make_world(tmp_path)
    s = w.s
    rng = random.Random(seed_value)
    chars = [s.entity_ids[n] for n in ("张三", "李四", "周衡")]
    imgs = [await _asset(w, png_bytes((i, 7, 9))) for i in range(24)]
    async with w.env.write() as u:
        await w.entities.update_entity(chars[0], avatar_ref=imgs[0].id)
    targets = [
        ("world", s.world_id, "gallery"),
        ("entity", s.entity_ids["酒馆"], "gallery"),
        ("entity", chars[1], "gallery"),
        ("channel", s.channel_id, "gallery"),
        ("act", s.act_id, "gallery"),
    ]
    expected_by_entity: dict[str, set[str]] = {c: {imgs[0].id} for c in chars}
    async with w.env.write() as u:
        for img in imgs[1:18]:
            kind, tid, slot = rng.choice(targets)
            if rng.random() < 0.5:
                k = {"scope": "common", "known_by": []}
            else:
                k = {"scope": "secret", "known_by": rng.sample(chars, rng.randint(0, 2))}
            await w.bindings.bind(asset_id=img.id, target={"kind": kind, "id": tid}, slot=slot, knowledge=k)
            for c in chars:
                if k["scope"] == "common" or c in k["known_by"]:
                    expected_by_entity[c].add(img.id)
        # 插图：公共 fact / 秘密 fact（只周衡知道）/ 被终止的 fact
        await w.bindings.bind(asset_id=imgs[18].id, target=f"fact:{s.fact_ids['钥匙']}", slot="illustration")
        await w.bindings.bind(asset_id=imgs[19].id, target=f"fact:{s.fact_ids['名单']}", slot="illustration")
        await w.bindings.bind(asset_id=imgs[20].id, target=f"fact:{s.fact_ids['位置']}", slot="illustration")
        await w.facts.terminate_fact(s.fact_ids["位置"], act_id=s.act_id, cause="event")
    for c in chars:
        expected_by_entity[c].add(imgs[18].id)
    expected_by_entity[s.entity_ids["周衡"]].add(imgs[19].id)
    # imgs[21..23] 未绑定（库存）：只有作者看得见
    for c in chars:
        view = MediaView.role(c, channel_id=s.channel_id, act_id=s.act_id)
        async with w.env.read() as u:
            v = await w.common.visible_assets(s.world_id, view)
            assert v == expected_by_entity[c], c
            listed = {a.id for a in (await w.assets.list_assets(s.world_id, view=view, limit=200)).items}
            assert listed == v
            for a in imgs:
                if a.id in v:
                    got = await w.assets.get_asset(a.id, view=view)
                    assert got.provenance.prompt_snapshot is None
                    await w.assets.open_content(a.id, view=view)
                else:
                    with pytest.raises(DomainError) as e:
                        await w.assets.open_content(a.id, view=view)
                    assert e.value.code == ErrorCode.E_VISIBILITY_DENIED and e.value.http_status == 403
            # 被终止的 fact 的插图在这条线上不可见；插图端点 404
            assert imgs[20].id not in v
            with pytest.raises(DomainError) as e:
                await w.bindings.illustrations(s.fact_ids["位置"], view=view)
            assert e.value.code == ErrorCode.E_NOT_FOUND
    # 别条线上的幕：lineage 不含 → 该幕绑定不相干
    async with w.env.read() as u:
        v_root = await w.common.visible_assets(
            s.world_id, MediaView.role(chars[0], channel_id=s.channel_id, act_id=None)
        )
        bs = await u.media_bindings.for_world(s.world_id)
        act_only = {b.asset_id for b in bs if b.target.kind == "act"} - {
            b.asset_id for b in bs if b.target.kind != "act"
        }
        assert not (act_only & v_root)
        # 作者视图：全部可见
        assert len((await w.assets.list_assets(s.world_id, limit=200)).items) == len(imgs)


async def test_patch_knowledge_takes_effect_immediately(tmp_path):
    w = await make_world(tmp_path)
    s = w.s
    a = await _asset(w)
    async with w.env.write() as u:
        b = (await w.bindings.bind(asset_id=a.id, target=f"channel:{s.channel_id}", slot="cover")).binding
    lisi = MediaView.role(s.entity_ids["李四"], channel_id=s.channel_id, act_id=s.act_id)
    async with w.env.read() as u:
        assert a.id in await w.common.visible_assets(s.world_id, lisi)
    async with w.env.write() as u:
        await w.bindings.patch_binding_knowledge(b.id, {"scope": "secret", "known_by": [s.entity_ids["周衡"]]})
    async with w.env.read() as u:
        assert a.id not in await w.common.visible_assets(s.world_id, lisi)
        zh = MediaView.role(s.entity_ids["周衡"], channel_id=s.channel_id, act_id=s.act_id)
        assert a.id in await w.common.visible_assets(s.world_id, zh)
        # 其他剧本视角：channel 绑定不相干
        assert a.id not in await w.common.visible_assets(
            s.world_id, MediaView.role(s.entity_ids["周衡"], channel_id="chn_x")
        )


async def test_resolve_slots_fallback_chain(tmp_path):  # T-MED-10
    w = await make_world(tmp_path)
    s = w.s
    world_cover, ch_cover = await _asset(w, png_bytes((1, 0, 0))), await _asset(w, png_bytes((2, 0, 0)))
    place_scene, act_scene = await _asset(w, png_bytes((3, 0, 0))), await _asset(w, png_bytes((4, 0, 0)))
    ch_bgm, act_bgm = await _asset(w, wav_bytes(0.1)), await _asset(w, wav_bytes(0.2))
    place_amb = await _asset(w, wav_bytes(0.3))
    async with w.env.write() as u:
        await (await w.env.load(TimelineService)).update_draft_meta(s.act_id, scene=Scene(place="城南酒馆", time="夜"))
        await w.bindings.bind(asset_id=world_cover.id, target=f"world:{s.world_id}", slot="cover")
        await w.bindings.bind(asset_id=place_scene.id, target=f"entity:{s.entity_ids['酒馆']}", slot="scene")
        await w.bindings.bind(asset_id=place_amb.id, target=f"entity:{s.entity_ids['酒馆']}", slot="ambience")
        await w.bindings.bind(asset_id=ch_bgm.id, target=f"channel:{s.channel_id}", slot="bgm")
    async with w.env.read() as u:
        v = await w.bindings.resolve_slots(channel_id=s.channel_id, act_id=s.act_id)
        assert v.cover.asset_id == world_cover.id and v.cover.source_kind == "world"
        assert v.scene.asset_id == place_scene.id and v.scene.source_kind == "entity"
        assert v.bgm.asset_id == ch_bgm.id and v.ambience.asset_id == place_amb.id
    async with w.env.write() as u:
        await w.bindings.bind(asset_id=ch_cover.id, target=f"channel:{s.channel_id}", slot="cover")
        await w.bindings.bind(
            asset_id=act_scene.id,
            target=f"act:{s.act_id}",
            slot="scene",
            knowledge={"scope": "secret", "known_by": [s.entity_ids["周衡"]]},
        )
        await w.bindings.bind(asset_id=act_bgm.id, target=f"act:{s.act_id}", slot="bgm")
    async with w.env.read() as u:
        v = await w.bindings.resolve_slots(channel_id=s.channel_id, act_id=s.act_id)
        assert (v.cover.asset_id, v.scene.asset_id, v.bgm.asset_id) == (ch_cover.id, act_scene.id, act_bgm.id)
        # 不知道幕场景图的人：跳过这一级，落到地点
        v2 = await w.bindings.resolve_slots(channel_id=s.channel_id, act_id=s.act_id, as_entity=s.entity_ids["张三"])
        assert v2.scene.asset_id == place_scene.id
        v3 = await w.bindings.resolve_slots(channel_id=s.channel_id, act_id=s.act_id, as_entity=s.entity_ids["周衡"])
        assert v3.scene.asset_id == act_scene.id
        assert (await w.bindings.resolve_slots(channel_id=s.channel_id)).to_dict()["scene"] is None
