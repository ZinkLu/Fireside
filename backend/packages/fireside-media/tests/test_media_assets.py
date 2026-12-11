"""Upload, immutability, garbage collection and integrity of media assets."""

from __future__ import annotations

import io
import json
import time

import pytest
from PIL import Image, PngImagePlugin
from sqlalchemy import text

from fireside_files.probes import PillowImageProbe

from fireside_kernel.errors import DomainError, ErrorCode
from fireside_media.service.assets import MediaAssetService
from fireside_media.config import MediaConfig
from fireside_store.orm.session import get_current_session

from tests.support.media import encoded, jpeg_with_exif, make_world, noise_image, png_bytes, wav_bytes


async def _upload(w, data, *, assets=None, **kw):
    async with w.env.write():
        r = await (assets or w.assets).upload_asset(world_id=kw.pop("world_id", w.s.world_id), data=data, **kw)
    return r


async def test_upload_dedupe_and_exif_stripped(tmp_path):
    w = await make_world(tmp_path)
    data = jpeg_with_exif()
    assert Image.open(io.BytesIO(data)).getexif()
    r1 = await _upload(w, data, filename="Mara.jpg", declared_mime="image/jpeg")
    assert r1.created and r1.asset.kind == "image" and r1.asset.mime == "image/jpeg"
    assert r1.asset.title == "Mara" and (r1.asset.width, r1.asset.height) == (80, 60)
    r2 = await _upload(w, data, filename="again.jpg")
    assert not r2.created and r2.asset.id == r1.asset.id
    refs = list(w.blobs.iter_refs())
    assert refs == [r1.asset.blob_ref]
    stored = w.blobs.read(refs[0])
    assert not Image.open(io.BytesIO(stored)).getexif()
    assert b"SecretCam" not in stored
    names = [e.name for e in w.env.events]
    assert names.count("media.created") == 1
    r3 = await _upload(w, data, world_id=None)
    assert r3.created and r3.asset.id != r1.asset.id and r3.asset.blob_ref == r1.asset.blob_ref
    assert len(list(w.blobs.iter_refs())) == 1


async def test_upload_rejects_svg_and_oversize(tmp_path):
    w = await make_world(tmp_path)
    svg = b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    with pytest.raises(DomainError) as e:
        await _upload(w, svg, declared_mime="image/png")
    assert e.value.code == ErrorCode.E_MEDIA_UNSUPPORTED
    with pytest.raises(DomainError) as e:
        await _upload(w, b"<html><body>hi</body></html>", declared_mime="image/png")
    assert e.value.code == ErrorCode.E_MEDIA_UNSUPPORTED
    with pytest.raises(DomainError) as e:
        await _upload(w, b"GIF89a....", declared_mime="image/gif")
    assert e.value.code == ErrorCode.E_MEDIA_UNSUPPORTED
    with pytest.raises(DomainError) as e:
        await _upload(
            w,
            png_bytes(size=(300, 300)),
            assets=await w.build(MediaAssetService, config=MediaConfig(max_upload_mb=0.0001)),
        )
    assert e.value.code == ErrorCode.E_PAYLOAD_TOO_LARGE and e.value.http_status == 413
    assert list(w.blobs.iter_refs()) == []


async def test_audio_upload_probe(tmp_path):
    w = await make_world(tmp_path)
    r = await _upload(w, wav_bytes(0.5), filename="Rain.wav", role="ambience")
    assert r.asset.kind == "audio" and r.asset.mime == "audio/wav" and r.asset.duration_ms == 500
    with pytest.raises(DomainError) as e:
        await _upload(w, wav_bytes(0.25), role="portrait")
    assert e.value.code == ErrorCode.E_VALIDATION


async def test_meta_patch_and_provenance_immutable(tmp_path):
    w = await make_world(tmp_path)
    a = (await _upload(w, png_bytes(), filename="x.png", license_note="CC-BY")).asset
    async with w.env.write() as u:
        out = await w.assets.update_asset_meta(
            a.id, {"title": "Tavern", "tags": ["Night", " "], "role": "scene", "caption": "Description"}
        )
    assert out.title == "Tavern" and out.tags == ("Night",) and out.role == "scene" and out.caption == "Description"
    for patch in ({"provenance": {"kind": "uploaded"}}, {"mime": "image/webp"}, {"blob_ref": "0" * 64}):
        with pytest.raises(DomainError) as e:
            async with w.env.write() as u:
                await w.assets.update_asset_meta(a.id, patch)
        assert e.value.code == ErrorCode.E_IMMUTABLE
    async with w.env.write() as u:
        with pytest.raises(DomainError) as e:
            await w.env.sql("UPDATE media_assets SET prov_kind = 'generated' WHERE id = ?", (a.id,))
        assert e.value.code == ErrorCode.E_IMMUTABLE
    async with w.env.write() as u:
        assert (await w.assets.get_asset(a.id)).provenance.kind == "uploaded"
        assert (await w.assets.get_asset(a.id)).license_note == "CC-BY"


async def test_purge_in_use_then_gc(tmp_path):
    w = await make_world(tmp_path)
    a = (await _upload(w, png_bytes(), role="reference")).asset
    async with w.env.write() as u:
        await w.entities.update_entity(w.s.entity_ids["Mara"], avatar_ref=a.id)
        await w.env.sql(
            "INSERT INTO principals(id, kind, display_name, avatar_ref, created_at) VALUES (?,?,?,?,?)",
            ("prn_01J00000000000000000000000", "owner", "Me", a.id, "2026-01-01T00:00:00Z"),
        )
    with pytest.raises(DomainError) as e:
        async with w.env.write() as u:
            await w.assets.purge_asset(a.id)
    assert e.value.code == ErrorCode.E_MEDIA_IN_USE
    assert e.value.details == {
        "entity_avatar_ids": [w.s.entity_ids["Mara"]],
        "entity_meta_ids": [],
        "entity_body_ids": [],
        "principal_ids": ["prn_01J00000000000000000000000"],
        "module_cover_ids": [],
        "module_version_ids": [],
        "world_snapshot_ids": [],
        "rule_snapshot_ids": [],
    }
    async with w.env.write() as u:
        await w.entities.update_entity(w.s.entity_ids["Mara"], clear_avatar=True)
        await w.env.sql("UPDATE principals SET avatar_ref = NULL")
        await w.assets.archive_asset(a.id)
        await w.assets.purge_asset(a.id)
    async with w.env.write() as u:
        assert await u.media_assets.get(a.id) is None
        dry = await w.gc.gc_blobs(dry_run=True)
        assert dry.orphans == 1 and dry.freed_bytes > 0 and w.blobs.exists(a.blob_ref)
        rep = await w.gc.gc_blobs(dry_run=False)
    assert rep.orphans == 1 and not w.blobs.exists(a.blob_ref)


async def test_purge_blocked_by_frozen_version(tmp_path):
    from fireside_play.service.games import GameService
    from fireside_authoring.service.modules import ModuleService

    w = await make_world(tmp_path)
    a = (await _upload(w, png_bytes(), role="portrait")).asset
    modules = await w.env.load(ModuleService)
    games = await w.env.load(GameService)
    async with w.env.write():
        await w.entities.update_entity(w.s.entity_ids["Mara"], avatar_ref=a.id)
        frozen = await modules.save_version(w.s.module_id)
        await games.open(frozen.id)
        await w.entities.update_entity(w.s.entity_ids["Mara"], clear_avatar=True)
    async with w.env.read():
        refs = await w.assets.references(a.id)
    assert refs.module_version_ids == (frozen.id,)
    assert "seat_ids" not in refs.to_dict()
    with pytest.raises(DomainError) as blocked:
        async with w.env.write():
            await modules.delete(w.s.module_id)
    assert blocked.value.code in (ErrorCode.E_MEDIA_IN_USE, ErrorCode.E_VALIDATION)
    with pytest.raises(DomainError) as e:
        async with w.env.write():
            await w.assets.purge_asset(a.id)
    assert e.value.code == ErrorCode.E_MEDIA_IN_USE
    async with w.env.write():
        dry = await w.gc.gc_blobs(dry_run=True)
    assert dry.orphans == 0 and w.blobs.exists(a.blob_ref)


async def test_archive_hidden_from_list_and_reupload_reactivates(tmp_path):
    w = await make_world(tmp_path)
    a = (await _upload(w, png_bytes())).asset
    async with w.env.write() as u:
        await w.assets.archive_asset(a.id)
    async with w.env.read() as u:
        assert (await w.assets.list_assets(w.s.world_id)).items == ()
        assert [x.id for x in (await w.assets.list_assets(w.s.world_id, status="archived")).items] == [a.id]
    r = await _upload(w, png_bytes())
    assert not r.created and r.asset.status == "active"


async def test_list_paging_and_filters(tmp_path):
    w = await make_world(tmp_path)
    ids = [(await _upload(w, png_bytes((i * 20, 0, 0)), title=f"Image {i}")).asset.id for i in range(5)]
    await _upload(w, wav_bytes(), title="Sound")
    async with w.env.read() as u:
        p1 = await w.assets.list_assets(w.s.world_id, kind="image", limit=2)
        p2 = await w.assets.list_assets(w.s.world_id, kind="image", limit=2, cursor=p1.next_cursor)
        p3 = await w.assets.list_assets(w.s.world_id, kind="image", limit=2, cursor=p2.next_cursor)
        assert [a.id for a in p1.items + p2.items + p3.items] == list(reversed(ids))
        assert p3.next_cursor is None
        assert [a.title for a in (await w.assets.list_assets(w.s.world_id, q="Sou")).items] == ["Sound"]


async def test_content_is_the_stored_original(tmp_path):
    w = await make_world(tmp_path)
    data = png_bytes(size=(600, 300))
    a = (await _upload(w, data)).asset
    async with w.env.read():
        orig = await w.assets.open_content(a.id)
    assert orig.path is not None and orig.etag == a.blob_ref and orig.mime == "image/png"
    assert orig.path.read_bytes() == data == w.blobs.read(a.blob_ref)
    assert list((w.blobs.root / "derived").iterdir()) == []


class LegacyStripProbe(PillowImageProbe):
    """strip_metadata before lossless stripping: PNG and WebP were decoded and re-encoded."""

    def strip_metadata(self, data: bytes) -> bytes:
        with Image.open(io.BytesIO(data)) as im:
            im.load()
            fmt = im.format
            clean = Image.new(im.mode, im.size)
            clean.paste(im)
        return encoded(clean, fmt, **({"lossless": True} if fmt == "WEBP" else {"optimize": False}))


def _pixels(data: bytes) -> bytes:
    with Image.open(io.BytesIO(data)) as im:
        return im.convert("RGBA").tobytes()


@pytest.mark.parametrize("fmt", ["PNG", "WEBP"])
async def test_upload_stores_the_master_as_sent_and_releases_the_write_lock_sooner(tmp_path, fmt):
    w = await make_world(tmp_path)
    info = PngImagePlugin.PngInfo()
    info.add_text("parameters", "secret prompt")
    options = {"pnginfo": info} if fmt == "PNG" else {"quality": 82, "xmp": b"<x:secret/>"}
    data = encoded(noise_image(), fmt, **options)
    legacy = await w.build(MediaAssetService, image_probe=LegacyStripProbe())
    await _upload(w, png_bytes(), title="Warm-up")

    async def timed(assets, payload):
        started = time.perf_counter()
        async with w.env.write():
            result = await assets.upload_asset(world_id=w.s.world_id, data=payload)
        return result.asset, time.perf_counter() - started

    before, before_s = await timed(legacy, data)
    after, after_s = await timed(w.assets, data)
    stored = w.blobs.read(after.blob_ref)
    assert after.size_bytes == len(stored) <= len(data)
    assert b"secret" not in stored
    assert _pixels(stored) == _pixels(data)
    assert after_s * 2 < before_s, (after_s, before_s)
    if fmt == "WEBP":
        assert before.size_bytes > 2 * len(data), "The lossless re-encode inflated lossy masters"


async def test_missing_content_and_integrity(tmp_path):
    w = await make_world(tmp_path)
    a = (await _upload(w, png_bytes())).asset
    b = (await _upload(w, png_bytes((1, 2, 3)))).asset
    w.blobs.local_path(a.blob_ref).unlink()
    w.blobs.put(b"orphan-bytes", mime="application/octet-stream")
    p = w.blobs.local_path(b.blob_ref)
    p.chmod(0o644)
    p.write_bytes(b"tampered")
    async with w.env.read() as u:
        with pytest.raises(DomainError) as e:
            await w.assets.open_content(a.id)
        assert e.value.code == ErrorCode.E_MEDIA_CONTENT_MISSING
        checks = {c.name: c for c in await w.gc.integrity_check()}
    assert checks["blobs_missing"].count == 1 and checks["blobs_missing"].status == "fail"
    assert checks["blobs_orphans"].count == 1
    assert checks["blobs_integrity"].count == 1


async def test_references_follow_asset_ids_inside_document_metadata(tmp_path):
    """Typed metadata may name assets anywhere in its JSON; live documents and frozen versions both count."""
    from fireside_models.ids import new_module_version_id

    w = await make_world(tmp_path)
    a = (await _upload(w, png_bytes(), role="portrait")).asset
    meta = json.dumps({"seat": "player", "expression": {"calm": a.id}})
    async with w.env.read():
        seeded = await w.env.repos.module_versions.get(w.s.version_id)
    assert seeded is not None
    content = seeded.content.model_dump(mode="json")
    for entity in content["entities"]:
        if entity["id"] == w.s.entity_ids["Mara"]:
            entity["meta"] = json.loads(meta)
    frozen_id = new_module_version_id()
    async with w.env.write():
        await w.env.sql("UPDATE documents SET meta_json = ? WHERE id = ?", (meta, w.s.entity_ids["Mara"]))
        # A frozen version is immutable, so the one that names the asset in its metadata is written directly.
        await w.env.sql(
            "INSERT INTO module_versions (id, module_id, number, label, fingerprint, content_json, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (frozen_id, w.s.module_id, 2, "Frozen", "f", json.dumps(content), "2026-01-01T00:00:00Z"),
        )
    async with w.env.read():
        refs = await w.assets.references(a.id)
    assert refs.entity_meta_ids == (w.s.entity_ids["Mara"],)
    assert refs.module_version_ids == (frozen_id,)
    with pytest.raises(DomainError) as e:
        async with w.env.write():
            await w.assets.purge_asset(a.id)
    assert e.value.code == ErrorCode.E_MEDIA_IN_USE
    assert e.value.details["entity_meta_ids"] == [w.s.entity_ids["Mara"]]


async def test_references_follow_standalone_body_images_across_live_frozen_and_container_delete(tmp_path):
    """Standalone body asset refs block purge across live docs, frozen module/world/rule snapshots, and allow container delete for internal refs."""
    from fireside_models.ids import EntityId, RuleSnapshotId, stable_id
    from fireside_models.rule import RuleDocument, RuleSnapshot, rule_fingerprint
    from fireside_models.world import Entity, TreeNode, WorldEdition, WorldSnapshot
    from fireside_authoring.service.modules import ModuleService
    from fireside_authoring.service.worlds import WorldService

    w = await make_world(tmp_path)
    worlds = await w.env.load(WorldService)
    modules = await w.env.load(ModuleService)

    live_img = (await _upload(w, png_bytes((11, 22, 33)), role="reference")).asset
    ignored_img = (await _upload(w, png_bytes((44, 55, 66)), role="reference")).asset
    world_img = (await _upload(w, png_bytes((77, 88, 99)), role="reference")).asset
    rule_img = (await _upload(w, png_bytes((101, 102, 103)), role="reference")).asset

    body = (
        f"Intro paragraph with inline ![ignored](asset:{ignored_img.id}).\n\n"
        f"```markdown\n![fenced](asset:{ignored_img.id})\n```\n\n"
        f"![Snow night](asset:{live_img.id})\n"
    )
    async with w.env.write():
        await w.entities.update_entity(w.s.entity_ids["Tavern"], body_markdown=body)

    # Inline and fenced references do not count; standalone body reference blocks purge.
    async with w.env.read():
        ignored_refs = await w.assets.references(ignored_img.id)
        live_refs = await w.assets.references(live_img.id)
    assert ignored_refs.empty
    assert live_refs.entity_body_ids == (w.s.entity_ids["Tavern"],)
    assert live_refs.module_version_ids == ()

    with pytest.raises(DomainError) as exc:
        async with w.env.write():
            await w.assets.purge_asset(live_img.id)
    assert exc.value.code == ErrorCode.E_MEDIA_IN_USE
    assert exc.value.details["entity_body_ids"] == [w.s.entity_ids["Tavern"]]

    # Freezing a module version records module_version_ids ref even after the live body drops it.
    async with w.env.write():
        frozen = await modules.save_version(w.s.module_id, label="With body art")
        await w.entities.update_entity(w.s.entity_ids["Tavern"], body_markdown="Cleared.")
    async with w.env.read():
        frozen_refs = await w.assets.references(live_img.id)
    assert frozen_refs.entity_body_ids == ()
    assert frozen_refs.module_version_ids == (frozen.id,)

    # Frozen rule snapshot body ref blocks purge via rule_snapshot_ids.
    rule_doc_id = EntityId("ent_rule_body_art")
    rule_doc = RuleDocument(
        id=rule_doc_id,
        container_id=w.s.world_id,
        name="Combat Diagram",
        doc_type="text",
        body_markdown=f"Rules overview.\n\n![Flanking](asset:{rule_img.id})\n",
        path="Combat Diagram",
    )
    rule_tree = (TreeNode(id=rule_doc_id, kind="file"),)
    fp = rule_fingerprint("bodytest", "Body Test Rules", (), rule_tree, (rule_doc,))
    rsn = RuleSnapshot(
        id=RuleSnapshotId(stable_id("rsn", fp)),
        system="bodytest",
        title="Body Test Rules",
        fingerprint=fp,
        doc_types=(),
        file_tree=rule_tree,
        documents=(rule_doc,),
    )
    async with w.env.write():
        await w.env.repos.rule_snapshots.archive(rsn)
    async with w.env.read():
        rule_refs = await w.assets.references(rule_img.id)
    assert rule_refs.rule_snapshot_ids == (rsn.id,)

    # Pinned world snapshot body ref blocks purge via world_snapshot_ids.
    async with w.env.write():
        src_world = await worlds.create_world(name="Source Atlas")
        src_doc = await w.entities.create_entity(
            src_world.id,
            name="Harbor Map",
            body_markdown=f"Atlas entry.\n\n![Harbor](asset:{world_img.id})\n",
        )
        wsnap = WorldSnapshot(
            edition=WorldEdition(
                world_id=src_world.id,
                name=src_world.name,
                file_tree=(TreeNode(id=src_doc.id, kind="file"),),
            ),
            documents=(
                Entity(
                    id=src_doc.id,
                    container_id=src_world.id,
                    name=src_doc.name,
                    body_markdown=src_doc.body_markdown,
                ),
            ),
        )
        await w.env.repos.worlds.save_snapshot(wsnap)
        pin_mod = await modules.create(title="Pinned Module")
        mod_row = await w.env.repos.modules.get(pin_mod.module.id)
        assert mod_row is not None
        await w.env.repos.modules.save(mod_row.model_copy(update={"sources": (wsnap.binding,)}))
    async with w.env.read():
        world_refs = await w.assets.references(world_img.id)
    assert wsnap.binding.snapshot_id in world_refs.world_snapshot_ids

    # Container deletion treats container-local body refs as internal and succeeds.
    async with w.env.write():
        temp_world = await worlds.create_world(name="Disposable World")
        local_asset = (
            await w.assets.upload_asset(world_id=temp_world.id, data=png_bytes((200, 150, 50)), role="reference")
        ).asset
        await w.entities.create_entity(
            temp_world.id,
            name="Sketch",
            body_markdown=f"Notes.\n\n![Local sketch](asset:{local_asset.id})\n",
        )
    async with w.env.write():
        await worlds.delete_world(temp_world.id)
    async with w.env.read():
        assert await w.env.repos.worlds.get(temp_world.id) is None


async def test_references_and_gc_track_module_cover_across_live_frozen_and_delete(tmp_path):
    """Module cover_ref blocks purge across live modules and frozen versions and clears cleanly on delete + GC."""
    from fireside_authoring.service.modules import ModuleService

    w = await make_world(tmp_path)
    modules = await w.env.load(ModuleService)
    cover = (await _upload(w, png_bytes((35, 90, 140), size=(640, 360)), role="cover", world_id=None)).asset
    audio = (await _upload(w, wav_bytes(0.25), role="bgm")).asset

    # Non-image or nonexistent asset cannot be assigned as a module cover.
    async with w.env.read():
        ws = await modules.get(w.s.module_id)
    with pytest.raises(DomainError) as bad_kind:
        async with w.env.write():
            await modules.update(w.s.module_id, expected_revision=ws.module.revision, cover_ref=audio.id)
    assert bad_kind.value.code == ErrorCode.E_VALIDATION

    # Setting live cover_ref records module_cover_ids and blocks purge.
    async with w.env.write():
        ws = await modules.update(w.s.module_id, expected_revision=ws.module.revision, cover_ref=cover.id)
    async with w.env.read():
        live_refs = await w.assets.references(cover.id)
    assert live_refs.module_cover_ids == (w.s.module_id,)
    assert live_refs.module_version_ids == ()

    with pytest.raises(DomainError) as in_use:
        async with w.env.write():
            await w.assets.purge_asset(cover.id)
    assert in_use.value.code == ErrorCode.E_MEDIA_IN_USE
    assert in_use.value.details["module_cover_ids"] == [w.s.module_id]

    # Freezing a version retains the cover ref in module_version_ids even after clearing the live cover.
    async with w.env.write():
        frozen = await modules.save_version(w.s.module_id, label="With cover")
        await modules.update(w.s.module_id, expected_revision=ws.module.revision, clear_cover=True)
    async with w.env.read():
        frozen_refs = await w.assets.references(cover.id)
        checks = {c.name: c for c in await w.gc.integrity_check()}
    assert frozen_refs.module_cover_ids == ()
    assert frozen_refs.module_version_ids == (frozen.id,)
    assert checks["blobs_missing"].status == "ok" and checks["blobs_orphans"].count == 0
    with pytest.raises(DomainError) as still_used:
        async with w.env.write():
            await w.assets.purge_asset(cover.id)
    assert still_used.value.code == ErrorCode.E_MEDIA_IN_USE
    assert still_used.value.details["module_version_ids"] == [frozen.id]

    # Deleting the module drops its frozen versions so the cover can be purged and GC'd.
    async with w.env.write():
        await modules.delete(w.s.module_id)
        await w.assets.purge_asset(cover.id)
        dry = await w.gc.gc_blobs(dry_run=True)
        assert dry.orphans == 1 and w.blobs.exists(cover.blob_ref)
        gc_rep = await w.gc.gc_blobs(dry_run=False)
    assert gc_rep.orphans == 1 and not w.blobs.exists(cover.blob_ref)
    async with w.env.read():
        after_checks = {c.name: c for c in await w.gc.integrity_check()}
    assert after_checks["blobs_orphans"].count == 0 and after_checks["blobs_missing"].count == 0

    # A draft module's own container-local cover does not block deleting that draft module.
    async with w.env.write():
        draft = await modules.create(title="Draft Cover Module")
        local_cover = (
            await w.assets.upload_asset(
                world_id=draft.world.id, data=png_bytes((200, 110, 40), size=(640, 360)), role="cover"
            )
        ).asset
        await modules.update(draft.module.id, expected_revision=draft.module.revision, cover_ref=local_cover.id)
        await modules.delete(draft.module.id)
        await w.assets.purge_asset(local_cover.id)
        gc_draft = await w.gc.gc_blobs(dry_run=False)
    assert gc_draft.orphans == 1 and not w.blobs.exists(local_cover.blob_ref)
