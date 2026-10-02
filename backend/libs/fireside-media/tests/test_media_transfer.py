"""导出清单（assets_for_export）与导入还原（restore_imported_asset）：出处不可洗白、绑定重映射。"""

from __future__ import annotations

import ast
import hashlib
from dataclasses import replace
from pathlib import Path

import pytest

from fireside_kernel.errors import DomainError
from fireside_media import bind, create_generation, run_generation, upload_asset
from fireside_media.application.restore import restore_imported_asset
from fireside_media.domain.transfer import ExportAsset
from fireside_world.domain.model import Knowledge
from pydantic import TypeAdapter
from fireside_store.files.blobs import LocalFsBlobStore
from fireside_world.application import entities

from media_helpers import FakeMediaGateway, make_world, png_bytes, wav_bytes


async def test_export_manifest_and_restore_roundtrip(tmp_path):
    w = await make_world(tmp_path)
    s = w.s
    async with w.env.write() as u:
        up = (
            await upload_asset(
                u,
                w.blobs,
                w.probe,
                w.audio,
                world_id=s.world_id,
                data=png_bytes(),
                filename="酒馆.png",
                license_note="自绘",
            )
        ).asset
        au = (await upload_asset(u, w.blobs, w.probe, w.audio, world_id=s.world_id, data=wav_bytes(), role="bgm")).asset
        lib = (await upload_asset(u, w.blobs, w.probe, w.audio, world_id=s.world_id, data=png_bytes((5, 5, 5)))).asset
        await bind(
            u,
            asset_id=up.id,
            target=f"entity:{s.entity_ids['酒馆']}",
            slot="scene",
            knowledge={"scope": "secret", "known_by": [s.entity_ids["周衡"]]},
        )
        await bind(u, asset_id=up.id, target=f"fact:{s.fact_ids['钥匙']}", slot="illustration")
        await bind(u, asset_id=au.id, target=f"act:{s.act_id}", slot="bgm")
    job_id = None
    async with w.env.write() as u:
        job_id = (await create_generation(u, None, world_id=s.world_id, purpose="portrait", prompt={"text": "张三"})).id
    gen = (
        await run_generation(w.repos, FakeMediaGateway(), w.blobs, w.probe, job_id=job_id, transaction=w.transaction)
    ).output_asset_ids[0]
    async with w.env.write() as u:
        await entities.update_entity(u, s.entity_ids["张三"], avatar_ref=gen)
    async with w.env.read() as u:
        assert await u.media_assets.assets_for_export(s.world_id, include="none") == []
        world_only = await u.media_assets.assets_for_export(s.world_id)
        full = await u.media_assets.assets_for_export(s.world_id, act_ids=[s.act_id], channel_id=s.channel_id)
        uploaded = await u.media_assets.assets_for_export(
            s.world_id, act_ids=[s.act_id], channel_id=s.channel_id, include="uploaded_only"
        )
        with pytest.raises(DomainError):
            await u.media_assets.assets_for_export(s.world_id, include="bogus")
    assert {a.id for a in world_only} == {up.id, gen}  # 幕绑定不在世界级范围；库存不导出
    assert {a.id for a in full} == {up.id, au.id, gen} and lib.id not in {a.id for a in full}
    assert {a.id for a in uploaded} == {up.id, au.id}
    e_up = next(a for a in full if a.id == up.id)
    assert e_up.sha256 == e_up.blob_ref == up.blob_ref and e_up.filename == f"assets/{up.blob_ref}.png"
    assert e_up.provenance.kind == "uploaded" and e_up.provenance.license_note == "自绘"
    kinds = {(b.target_kind, b.slot): b for b in e_up.bindings}
    assert kinds[("fact", "illustration")].knowledge is None
    assert kinds[("entity", "scene")].knowledge == Knowledge(scope="secret", known_by=(s.entity_ids["周衡"],))
    e_gen = next(a for a in full if a.id == gen)
    assert e_gen.provenance.kind == "generated" and e_gen.provenance.prompt_snapshot.text == "张三"
    gen_doc = TypeAdapter(ExportAsset).dump_python(e_gen, mode="json")  # 交换文档里的 JSON 形状
    assert "generation_id" not in gen_doc["provenance"] and "import_job_id" not in gen_doc["provenance"]
    assert gen_doc["provenance"]["prompt_snapshot"]["text"] == "张三"

    # 还原到另一个库 / 世界
    w2 = await make_world(tmp_path / "other")
    s2 = w2.s
    remap = (
        {s.entity_ids[k]: s2.entity_ids[k] for k in s.entity_ids}
        | {s.fact_ids[k]: s2.fact_ids[k] for k in s.fact_ids}
        | {s.act_id: s2.act_id, s.channel_id: s2.channel_id}
    )
    blob_of = {a.id: w.blobs.read(a.blob_ref) for a in full}
    new_ids = {}
    async with w2.env.write() as u:
        for a in full:
            # 一半走类型化记录，一半走交换文档里的原始 JSON 对象（导入端读到的形状）
            entry = a if a.id != gen else TypeAdapter(ExportAsset).dump_python(a, mode="json")
            new_ids[a.id] = await restore_imported_asset(
                w2.blobs,
                u,
                s2.world_id,
                entry,
                blob_of[a.id],
                import_job_id="imp_01J00000000000000000000000",
                id_remap=remap,
            )
        await entities.update_entity(u, s2.entity_ids["张三"], avatar_ref=new_ids[gen])  # import 负责改写 avatar 引用
    async with w2.env.read() as u:
        g = await u.media_assets.get(new_ids[gen])
        assert g.provenance.kind == "imported" and g.provenance.origin.kind == "generated"
        assert g.provenance.origin.prompt_snapshot.text == "张三"
        assert g.provenance.import_job_id == "imp_01J00000000000000000000000"
        upn = await u.media_assets.get(new_ids[up.id])
        assert upn.provenance.origin.kind == "uploaded" and upn.license_note == "自绘"
        bs = {(b.target.kind, b.target.id, b.slot): b for b in await u.media_bindings.for_asset(upn.id)}
        assert set(bs) == {("entity", s2.entity_ids["酒馆"], "scene"), ("fact", s2.fact_ids["钥匙"], "illustration")}
        assert bs[("entity", s2.entity_ids["酒馆"], "scene")].knowledge.known_by == (s2.entity_ids["周衡"],)
        assert [b.target.id for b in await u.media_bindings.for_asset(new_ids[au.id])] == [s2.act_id]
        # 再导出再导入：出处链保留（不可洗白）
        again = await u.media_assets.assets_for_export(s2.world_id, act_ids=[s2.act_id], channel_id=s2.channel_id)
        e = next(x for x in again if x.sha256 == g.blob_ref)
        assert e.provenance.kind == "imported" and e.provenance.origin.kind == "generated"
        assert await u.media_assets.assets_for_export(
            s2.world_id, act_ids=[s2.act_id], channel_id=s2.channel_id, include="uploaded_only"
        ) == [x for x in again if x.provenance.origin.kind == "uploaded"]
    # 重复还原：去重命中，不建第二条
    async with w2.env.write() as u:
        again_id = await restore_imported_asset(
            w2.blobs,
            u,
            s2.world_id,
            e_up,
            blob_of[up.id],
            import_job_id="imp_01J00000000000000000000001",
            id_remap=remap,
        )
    assert again_id == new_ids[up.id]
    # 缺字节 / 摘要不符 / svg → None
    async with w2.env.write() as u:
        missing = replace(e_up, sha256="0" * 64)
        assert (
            await restore_imported_asset(w2.blobs, u, s2.world_id, missing, None, import_job_id="imp_x", id_remap=remap)
            is None
        )
        assert (
            await restore_imported_asset(
                w2.blobs, u, s2.world_id, e_up, b"tampered", import_job_id="imp_x", id_remap=remap
            )
            is None
        )
        svg = b"<svg/>"
        assert (
            await restore_imported_asset(
                w2.blobs,
                u,
                s2.world_id,
                replace(e_up, sha256=hashlib.sha256(svg).hexdigest()),
                svg,
                import_job_id="imp_x",
                id_remap=remap,
            )
            is None
        )


async def test_blob_store_layout(tmp_path):
    root = tmp_path / "blobs"
    (root / "tmp").mkdir(parents=True)
    (root / "tmp" / "leftover").write_bytes(b"x")
    b = LocalFsBlobStore(root)
    assert not (root / "tmp" / "leftover").exists()
    info = b.put(b"hello", mime="text/plain")
    assert info.ref == hashlib.sha256(b"hello").hexdigest() and info.size_bytes == 5
    p = root / "sha256" / info.ref[:2] / info.ref[2:4] / info.ref
    assert p.read_bytes() == b"hello" and b.local_path(info.ref) == p
    assert b.put(b"hello", mime="text/plain") == info
    assert list(b.iter_refs()) == [info.ref] and b.stat(info.ref).size_bytes == 5
    with b.open(info.ref) as f:
        assert f.read() == b"hello"
    b.put_derived(info.ref, "thumb", b"t", "image/webp")
    assert b.open_derived(info.ref, "thumb") == b"t"
    with pytest.raises(DomainError):
        b.read("../../etc/passwd")
    b.delete(info.ref)
    assert not b.exists(info.ref) and b.open_derived(info.ref, "thumb") is None
    with pytest.raises(DomainError) as e:
        b.read(info.ref)
    assert e.value.code.value == "E_MEDIA_CONTENT_MISSING"


async def test_media_package_does_not_import_store_pil_httpx():
    root = Path(__file__).parents[1] / "src" / "fireside_media"
    banned = ("fireside_store", "PIL", "httpx")
    for py in root.rglob("*.py"):
        tree = ast.parse(py.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for n in names:
                assert not n.split(".")[0] in banned, f"{py}: imports {n}"


async def test_request_uses_mediagen_types_when_available():
    from fireside_media.domain import gen_types

    mg_types = pytest.importorskip("fireside_mediagen.types")
    req = gen_types.make_request(
        purpose="portrait",
        prompt=gen_types.make_prompt(text="t", negative=None, seed=1),
        options={"n": 1},
        count=1,
        references=(gen_types.make_reference(data=b"x", mime="image/png"),),
        ctx=gen_types.make_ctx(world_id="wld_x", job_id="gen_x", entity_id="ent_x", model_override=None),
    )
    assert isinstance(req, mg_types.GenerationRequest) and isinstance(req.ctx, mg_types.MediaCallContext)
    assert str(req.purpose) == "portrait" and req.references[0].role == "style"
