"""T-EXP-19/20 + 批注：与 media / curation 仓储的集成（V-4c：素材不影响内容层；bundle 去重打包；往返还原）。"""

from __future__ import annotations

import copy
import functools
import hashlib
import io
import json
import zipfile

import pytest
from fireside_export import ExportOptions, RendererRegistry, create_export, validate_exchange

assets_app = pytest.importorskip("fireside_media.application.assets")
bindings_app = pytest.importorskip("fireside_media.application.bindings")
restore_mod = pytest.importorskip("fireside_media.application.restore")
blobs_mod = pytest.importorskip("fireside_store.files.blobs")
probes_mod = pytest.importorskip("fireside_store.files.probes")


def _png(color: tuple[int, int, int]) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (4, 4), color).save(buf, format="PNG")
    return buf.getvalue()


def _strip_media(doc: dict) -> dict:
    d = copy.deepcopy(doc)
    d.pop("assets", None)
    d.pop("id", None)
    d["world"].pop("cover", None)
    for e in d["entities"]:
        e.pop("avatar", None)
    for a in d.get("acts") or ():
        if a.get("scene"):
            a["scene"].pop("image", None)
            a["scene"].pop("bgm", None)
    return d


async def test_media_does_not_change_content_and_bundle_round_trips(played, store, tmp_path):
    from fireside_world.application import entities

    p = played
    blobs = blobs_mod.LocalFsBlobStore(tmp_path / "blobs")
    probe = probes_mod.PillowImageProbe()
    async with p.env.write() as u:
        portrait = (
            await assets_app.upload_asset(
                u, blobs, probe, None, world_id=p.sd.world_id, data=_png((200, 10, 10)), filename="张三.png"
            )
        ).asset
        scene = (
            await assets_app.upload_asset(
                u, blobs, probe, None, world_id=p.sd.world_id, data=_png((10, 10, 200)), filename="酒馆.png"
            )
        ).asset
        await entities.update_entity(u, p.sd.entity_ids["张三"], avatar_ref=portrait.id)
        await bindings_app.bind(u, asset_id=scene.id, target={"kind": "act", "id": p.act1}, slot="scene")
    reg = RendererRegistry.default(blobs=blobs, load_entry_points=False)
    docs = {}
    for kind, target in (("module", {"world_id": p.sd.world_id}), ("script", {"branch_id": p.sd.branch_id})):
        for media in ("none", "all"):
            async with p.env.write() as u:
                job = await create_export(
                    u,
                    store,
                    kind=kind,
                    target=target,
                    format="json",
                    registry=reg,
                    options=ExportOptions(include_media=media),
                )
            docs[(kind, media)] = json.loads(store.read(job.document_ref))
            assert validate_exchange(docs[(kind, media)]) == []
    for kind in ("module", "script"):
        assert _strip_media(docs[(kind, "none")]) == _strip_media(docs[(kind, "all")])
        assert "assets" not in docs[(kind, "none")]
    m = docs[("module", "all")]
    assert any(e.get("avatar") == portrait.id for e in m["entities"])
    assert all(a["provenance"]["kind"] == "uploaded" for a in m["assets"])
    s = docs[("script", "all")]
    assert s["acts"][0]["scene"]["image"] == scene.id

    async with p.env.write() as u:
        job = await create_export(
            u, store, kind="module", target={"world_id": p.sd.world_id}, format="bundle", registry=reg
        )
    data = store.read(job.artifact_ref)
    zf = zipfile.ZipFile(io.BytesIO(data))
    files = [n for n in zf.namelist() if n.startswith("assets/")]
    assert len(files) == 1  # 模组只带画像（场景图绑在幕上，不在模组范围）
    for n in files:
        assert hashlib.sha256(zf.read(n)).hexdigest() == n.split("/")[1].split(".")[0]

    from fireside_export import ExchangeSchemaValidator
    from fireside_import import load_module

    restorer = functools.partial(restore_mod.restore_imported_asset, blobs, p.env.repos)
    async with p.env.write() as u:
        res = await load_module(u, data, schema=ExchangeSchemaValidator(), filename="m.zip", restorer=restorer)
    assert res.job.stats.assets_restored == 1 and res.job.stats.assets_missing == 0
    async with p.env.read() as u:
        z = next(e for e in await u.entities.list(res.world_id) if e.name == "张三")
        assert z.avatar_ref and z.avatar_ref != portrait.id
        restored = await u.media_assets.get(z.avatar_ref)
        assert restored.world_id == res.world_id and restored.blob_ref == portrait.blob_ref


async def test_annotations_go_to_author_notes_only(played, store):
    ann = pytest.importorskip("fireside_curation.application.annotations")
    p = played
    async with p.env.write() as u:
        a = await ann.create_annotation(u, p.act1, kind="thread", text="钥匙的事还没交代")
    async with p.env.write() as u:
        job = await create_export(u, store, kind="script", target={"branch_id": p.sd.branch_id}, format="markdown")
        mod = await create_export(u, store, kind="module", target={"world_id": p.sd.world_id}, format="json")
        hidden = await create_export(
            u,
            store,
            kind="script",
            target={"branch_id": p.sd.branch_id},
            format="json",
            options=ExportOptions(include_author_notes=False),
        )
    md = store.read(job.artifact_ref).decode()
    assert "### 线头" in md and "> ▸ 钥匙的事还没交代" in md and f"<!-- annotation:{a.id} -->" in md
    assert "钥匙的事还没交代" not in store.read(mod.artifact_ref).decode()
    assert json.loads(store.read(hidden.artifact_ref))["annotations"] == []
    doc = json.loads(store.read(job.document_ref))
    assert doc["annotations"][0]["id"] == a.id and validate_exchange(doc) == []
