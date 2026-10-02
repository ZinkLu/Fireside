"""AC-MED-01 / 02 / 05 / 07(immutability) / 11 / 12(upload) + gc + integrity。"""

from __future__ import annotations

import io

import pytest
from PIL import Image

from fireside_kernel.errors import DomainError, ErrorCode
from fireside_media import (
    MediaConfig,
    archive_asset,
    bind,
    create_style_preset,
    gc_blobs,
    get_asset,
    integrity_check,
    list_assets,
    open_content,
    purge_asset,
    update_asset_meta,
    upload_asset,
)
from fireside_world.application import entities

from media_helpers import jpeg_with_exif, make_world, png_bytes, wav_bytes


async def _upload(w, data, **kw):
    async with w.env.write() as u:
        r = await upload_asset(u, w.blobs, w.probe, w.audio, world_id=kw.pop("world_id", w.s.world_id), data=data, **kw)
    return r


async def test_upload_dedupe_and_exif_stripped(tmp_path):  # AC-MED-01
    w = await make_world(tmp_path)
    data = jpeg_with_exif()
    assert Image.open(io.BytesIO(data)).getexif()  # 原图带 EXIF
    r1 = await _upload(w, data, filename="张三.jpg", declared_mime="image/jpeg")
    assert r1.created and r1.asset.kind == "image" and r1.asset.mime == "image/jpeg"
    assert r1.asset.title == "张三" and (r1.asset.width, r1.asset.height) == (80, 60)
    r2 = await _upload(w, data, filename="again.jpg")
    assert not r2.created and r2.asset.id == r1.asset.id
    refs = list(w.blobs.iter_refs())
    assert refs == [r1.asset.blob_ref]
    stored = w.blobs.read(refs[0])
    assert not Image.open(io.BytesIO(stored)).getexif()
    assert b"SecretCam" not in stored
    names = [e.name for e in w.env.events]
    assert names.count("media.created") == 1
    # 跨世界同内容：各一条资产，同一个 blob
    r3 = await _upload(w, data, world_id=None)
    assert r3.created and r3.asset.id != r1.asset.id and r3.asset.blob_ref == r1.asset.blob_ref
    assert len(list(w.blobs.iter_refs())) == 1


async def test_upload_rejects_svg_and_oversize(tmp_path):  # AC-MED-02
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
        await _upload(w, png_bytes(size=(300, 300)), config=MediaConfig(max_upload_mb=0.0001))
    assert e.value.code == ErrorCode.E_PAYLOAD_TOO_LARGE and e.value.http_status == 413
    assert list(w.blobs.iter_refs()) == []  # 不落盘


async def test_audio_upload_probe(tmp_path):
    w = await make_world(tmp_path)
    r = await _upload(w, wav_bytes(0.5), filename="雨.wav", role="ambience")
    assert r.asset.kind == "audio" and r.asset.mime == "audio/wav" and r.asset.duration_ms == 500
    with pytest.raises(DomainError) as e:
        await _upload(w, wav_bytes(0.25), role="portrait")
    assert e.value.code == ErrorCode.E_VALIDATION


async def test_meta_patch_and_provenance_immutable(tmp_path):  # AC-MED-07（不可变部分）
    w = await make_world(tmp_path)
    a = (await _upload(w, png_bytes(), filename="x.png", license_note="CC-BY")).asset
    async with w.env.write() as u:
        out = await update_asset_meta(
            u, a.id, {"title": "酒馆", "tags": ["夜", " "], "role": "scene", "caption": "说明"}
        )
    assert out.title == "酒馆" and out.tags == ("夜",) and out.role == "scene" and out.caption == "说明"
    for patch in ({"provenance": {"kind": "uploaded"}}, {"mime": "image/webp"}, {"blob_ref": "0" * 64}):
        with pytest.raises(DomainError) as e:
            async with w.env.write() as u:
                await update_asset_meta(u, a.id, patch)
        assert e.value.code == ErrorCode.E_IMMUTABLE
    # 触发器：直接改出处列 → E_IMMUTABLE
    async with w.env.write() as u:
        with pytest.raises(DomainError) as e:
            await w.env.sql("UPDATE media_assets SET prov_kind = 'generated' WHERE id = ?", (a.id,))
        assert e.value.code == ErrorCode.E_IMMUTABLE
    async with w.env.write() as u:
        assert (await get_asset(u, a.id)).provenance.kind == "uploaded"
        assert (await get_asset(u, a.id)).license_note == "CC-BY"


async def test_purge_in_use_then_gc(tmp_path):  # AC-MED-05
    w = await make_world(tmp_path)
    a = (await _upload(w, png_bytes(), role="reference")).asset
    async with w.env.write() as u:
        await entities.update_entity(u, w.s.entity_ids["张三"], avatar_ref=a.id)
        b = (await bind(u, asset_id=a.id, target={"kind": "world", "id": w.s.world_id}, slot="gallery")).binding
        sty = await create_style_preset(u, w.s.world_id, name="水墨", reference_asset_ids=[a.id])
        await w.env.sql(
            "INSERT INTO principals(id, kind, display_name, avatar_ref, created_at) VALUES (?,?,?,?,?)",
            ("prn_01J00000000000000000000000", "owner", "我", a.id, "2026-01-01T00:00:00Z"),
        )
    with pytest.raises(DomainError) as e:
        async with w.env.write() as u:
            await purge_asset(u, a.id)
    assert e.value.code == ErrorCode.E_MEDIA_IN_USE
    assert e.value.details == {
        "entity_avatar_ids": [w.s.entity_ids["张三"]],
        "principal_ids": ["prn_01J00000000000000000000000"],
        "binding_ids": [b.id],
        "style_preset_ids": [sty.id],
    }
    async with w.env.write() as u:
        await entities.update_entity(u, w.s.entity_ids["张三"], clear_avatar=True)
        await w.env.sql("UPDATE principals SET avatar_ref = NULL")
        from fireside_media import delete_style_preset, unbind

        await unbind(u, b.id)
        await delete_style_preset(u, sty.id)
        await archive_asset(u, a.id)
        await purge_asset(u, a.id)
    async with w.env.write() as u:
        assert await u.media_assets.get(a.id) is None
        dry = await gc_blobs(u, w.blobs, dry_run=True)
        assert dry.orphans == 1 and dry.freed_bytes > 0 and w.blobs.exists(a.blob_ref)
        rep = await gc_blobs(u, w.blobs, dry_run=False)
    assert rep.orphans == 1 and not w.blobs.exists(a.blob_ref)


async def test_archive_hidden_from_list_and_reupload_reactivates(tmp_path):
    w = await make_world(tmp_path)
    a = (await _upload(w, png_bytes())).asset
    async with w.env.write() as u:
        await archive_asset(u, a.id)
    async with w.env.read() as u:
        assert (await list_assets(u, w.s.world_id)).items == []
        assert [x.id for x in (await list_assets(u, w.s.world_id, status="archived")).items] == [a.id]
    r = await _upload(w, png_bytes())
    assert not r.created and r.asset.status == "active"


async def test_list_paging_and_filters(tmp_path):
    w = await make_world(tmp_path)
    ids = [(await _upload(w, png_bytes((i * 20, 0, 0)), title=f"图{i}")).asset.id for i in range(5)]
    await _upload(w, wav_bytes(), title="声音")
    async with w.env.read() as u:
        p1 = await list_assets(u, w.s.world_id, kind="image", limit=2)
        p2 = await list_assets(u, w.s.world_id, kind="image", limit=2, cursor=p1.next_cursor)
        p3 = await list_assets(u, w.s.world_id, kind="image", limit=2, cursor=p2.next_cursor)
        assert [a.id for a in p1.items + p2.items + p3.items] == list(reversed(ids))
        assert p3.next_cursor is None
        assert [a.title for a in (await list_assets(u, w.s.world_id, q="声")).items] == ["声音"]


async def test_thumbnail_variants(tmp_path):  # T-MED-11
    w = await make_world(tmp_path)
    a = (await _upload(w, png_bytes(size=(600, 300)))).asset
    async with w.env.read() as u:
        orig = await open_content(u, w.blobs, w.probe, a.id)
        assert orig.path is not None and orig.etag == a.blob_ref and orig.mime == "image/png"
        t1 = await open_content(u, w.blobs, w.probe, a.id, variant="thumb")
        assert t1.mime == "image/webp" and Image.open(io.BytesIO(t1.data)).size == (256, 128)
        t2 = await open_content(u, w.blobs, w.probe, a.id, variant="thumb")
        assert t2.data == t1.data
        w.blobs.clear_derived()
        assert w.blobs.open_derived(a.blob_ref, "thumb") is None
        t3 = await open_content(u, w.blobs, w.probe, a.id, variant="thumb")
        assert t3.data == t1.data
        with pytest.raises(DomainError) as e:
            await open_content(u, w.blobs, w.probe, a.id, variant="huge")
        assert e.value.code == ErrorCode.E_VALIDATION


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
            await open_content(u, w.blobs, w.probe, a.id)
        assert e.value.code == ErrorCode.E_MEDIA_CONTENT_MISSING
        checks = {c.name: c for c in await integrity_check(u, w.blobs)}
    assert checks["blobs_missing"].count == 1 and checks["blobs_missing"].status == "fail"
    assert checks["blobs_orphans"].count == 1
    assert checks["blobs_integrity"].count == 1
