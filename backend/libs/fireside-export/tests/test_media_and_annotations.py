"""T-EXP-19/20 + 批注：与 media / curation 仓储的集成（V-4c：素材不影响内容层；bundle 去重打包；往返还原）。"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import zipfile

import pytest
from fireside_export import ExportOptions, ExportService, RendererRegistry, validate_exchange

media_app = pytest.importorskip("fireside_media.application")
media_ports = pytest.importorskip("fireside_media.domain.ports")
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
    from fireside_export import ExchangeSchemaValidator
    from fireside_import import ExchangeSchema, ModuleLoaderService
    from fireside_kernel.blobs import BlobStore
    from fireside_media import MediaConfig
    from fireside_world.application import EntityService

    p = played
    blobs = blobs_mod.LocalFsBlobStore(tmp_path / "blobs")
    c = p.env.container
    c.bind_instance(BlobStore, blobs)
    c.bind_instance(media_ports.ImageProbe, probes_mod.PillowImageProbe())
    c.bind_instance(media_ports.AudioProbe, probes_mod.SimpleAudioProbe())
    c.bind_instance(MediaConfig, MediaConfig())
    c.bind_instance(RendererRegistry, RendererRegistry.default(blobs=blobs, load_entry_points=False))
    c.bind_instance(ExchangeSchema, ExchangeSchemaValidator())
    assets = await p.env.load(media_app.MediaAssetService)
    bindings = await p.env.load(media_app.MediaBindingService)
    svc = await p.env.load(ExportService)
    async with p.env.write():
        portrait = (
            await assets.upload_asset(world_id=p.sd.world_id, data=_png((200, 10, 10)), filename="张三.png")
        ).asset
        scene = (await assets.upload_asset(world_id=p.sd.world_id, data=_png((10, 10, 200)), filename="酒馆.png")).asset
        await (await p.env.load(EntityService)).update_entity(p.sd.entity_ids["张三"], avatar_ref=portrait.id)
        await bindings.bind(asset_id=scene.id, target={"kind": "act", "id": p.act1}, slot="scene")
    docs = {}
    for kind, target in (("module", {"world_id": p.sd.world_id}), ("script", {"branch_id": p.sd.branch_id})):
        for media in ("none", "all"):
            async with p.env.write():
                job = await svc.create_export(
                    kind=kind,
                    target=target,
                    format="json",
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

    async with p.env.write():
        job = await svc.create_export(kind="module", target={"world_id": p.sd.world_id}, format="bundle")
    data = store.read(job.artifact_ref)
    zf = zipfile.ZipFile(io.BytesIO(data))
    files = [n for n in zf.namelist() if n.startswith("assets/")]
    assert len(files) == 1  # 模组只带画像（场景图绑在幕上，不在模组范围）
    for n in files:
        assert hashlib.sha256(zf.read(n)).hexdigest() == n.split("/")[1].split(".")[0]

    restorer = (await p.env.load(media_app.MediaRestoreService)).restore_imported_asset
    loader = await p.env.load(ModuleLoaderService)
    async with p.env.write():
        res = await loader.load_module(data, filename="m.zip", restorer=restorer)
    assert res.job.stats.assets_restored == 1 and res.job.stats.assets_missing == 0
    async with p.env.read() as u:
        z = next(e for e in await u.entities.list(res.world_id) if e.name == "张三")
        assert z.avatar_ref and z.avatar_ref != portrait.id
        restored = await u.media_assets.get(z.avatar_ref)
        assert restored.world_id == res.world_id and restored.blob_ref == portrait.blob_ref


async def test_annotations_go_to_author_notes_only(played, store):
    curation = pytest.importorskip("fireside_curation.application")
    p = played
    svc = await p.env.load(ExportService)
    async with p.env.write():
        a = await (await p.env.load(curation.AnnotationService)).create_annotation(
            p.act1, kind="thread", text="钥匙的事还没交代"
        )
    async with p.env.write():
        job = await svc.create_export(kind="script", target={"branch_id": p.sd.branch_id}, format="markdown")
        mod = await svc.create_export(kind="module", target={"world_id": p.sd.world_id}, format="json")
        hidden = await svc.create_export(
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
