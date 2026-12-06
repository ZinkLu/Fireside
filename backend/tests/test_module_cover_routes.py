"""End-to-end HTTP tests for module covers, frozen versions, strict ZIPs, media lifecycle, and bundled samples."""

from __future__ import annotations

import io
import zipfile

from PIL import Image

from fireside.media.tests.media_helpers import png_bytes, wav_bytes
from tests.test_rules_restart import client_for

API = "/api/v1"


def _upload_image(client, world_id: str, rgb: tuple[int, int, int], *, name: str = "cover.png", role: str = "cover"):
    res = client.post(
        f"{API}/worlds/{world_id}/media",
        files={"file": (name, png_bytes(rgb, size=(960, 540)), "image/png")},
        data={"role": role, "title": name.removesuffix(".png")},
    )
    assert res.status_code in (200, 201), res.text
    return res.json()


def _create_ready_module(client, title: str = "Snow Watch"):
    ws = client.post(f"{API}/modules", json={"title": title, "seed": "A lantern burns in the pass."}).json()
    res = client.post(
        f"{API}/worlds/{ws['world']['id']}/entities",
        json={"name": "Mara", "doc_type": "character", "meta": {"seat": "player"}},
    )
    assert res.status_code == 201, res.text
    return client.get(f"{API}/modules/{ws['module']['id']}").json()


def test_module_cover_workspace_patch_lobby_projection_frozen_versions_and_zip_round_trip(tmp_path):
    """Covers patch cleanly, project responsive WebP ImageViews, freeze per version, and survive strict ZIP round-trip."""
    with client_for(tmp_path / "src") as src:
        ws = _create_ready_module(src)
        mid = ws["module"]["id"]
        wid = ws["world"]["id"]
        assert ws["module"]["cover_ref"] is None and ws["cover"] is None

        lib_initial = src.get(f"{API}/play/library").json()
        card_initial = next(m for m in lib_initial["modules"] if m["id"] == mid)
        assert card_initial["cover"] is None

        # Invalid or non-image cover_ref is rejected.
        bad_missing = src.patch(
            f"{API}/modules/{mid}",
            json={"expected_revision": ws["module"]["revision"], "cover_ref": "med_nonexistent"},
        )
        assert bad_missing.status_code == 400
        audio = src.post(
            f"{API}/worlds/{wid}/media",
            files={"file": ("wind.wav", wav_bytes(0.2), "audio/wav")},
            data={"role": "ambience"},
        ).json()
        bad_audio = src.patch(
            f"{API}/modules/{mid}",
            json={"expected_revision": ws["module"]["revision"], "cover_ref": audio["id"]},
        )
        assert bad_audio.status_code == 400

        # Upload cover #1, set it on module, and verify workspace + lobby card projection + WebP renditions.
        cover1 = _upload_image(src, wid, (24, 68, 108), name="cover-one.png")
        patched1 = src.patch(
            f"{API}/modules/{mid}",
            json={"expected_revision": ws["module"]["revision"], "cover_ref": cover1["id"]},
        )
        assert patched1.status_code == 200, patched1.text
        ws1 = patched1.json()
        assert ws1["module"]["cover_ref"] == cover1["id"]
        assert ws1["cover"] == cover1["image"]

        lib1 = src.get(f"{API}/play/library").json()
        card1 = next(m for m in lib1["modules"] if m["id"] == mid)
        assert card1["cover"] == cover1["image"]
        for variant in ("thumb", "medium", "wide"):
            img_res = src.get(f"{API}/media/img/{cover1['key']}/{variant}.webp")
            assert img_res.status_code == 200 and img_res.headers["content-type"] == "image/webp"
            with Image.open(io.BytesIO(img_res.content)) as rendered:
                assert rendered.format == "WEBP"

        # Freeze v1 with cover #1, then replace live cover with cover #2 and freeze v2.
        v1 = src.post(f"{API}/modules/{mid}/versions", json={"label": "First edition"}).json()
        cover2 = _upload_image(src, wid, (128, 42, 42), name="cover-two.png")
        ws2 = src.patch(
            f"{API}/modules/{mid}",
            json={"expected_revision": ws1["module"]["revision"], "cover_ref": cover2["id"]},
        ).json()
        assert ws2["module"]["cover_ref"] == cover2["id"]
        assert ws2["cover"] == cover2["image"]
        v2 = src.post(f"{API}/modules/{mid}/versions", json={"label": "Second edition"}).json()
        assert v2["id"] != v1["id"] and v2["fingerprint"] != v1["fingerprint"]

        # Both cover #1 (frozen in v1) and cover #2 (live + frozen in v2) are tracked and protected from purge.
        refs1 = src.get(f"{API}/media/{cover1['id']}/references").json()
        assert refs1["module_cover_ids"] == []
        assert refs1["module_version_ids"] == [v1["id"]]
        assert src.delete(f"{API}/media/{cover1['id']}", params={"purge": "true"}).status_code == 409

        refs2 = src.get(f"{API}/media/{cover2['id']}/references").json()
        assert refs2["module_cover_ids"] == [mid]
        assert refs2["module_version_ids"] == [v2["id"]]
        assert src.delete(f"{API}/media/{cover2['id']}", params={"purge": "true"}).status_code == 409

        # Clearing via cover_ref=null and via clear_cover=true both clear the live cover without mutating frozen v1/v2.
        ws_cleared = src.patch(
            f"{API}/modules/{mid}",
            json={"expected_revision": ws2["module"]["revision"], "cover_ref": None},
        ).json()
        assert ws_cleared["module"]["cover_ref"] is None and ws_cleared["cover"] is None
        assert next(m for m in src.get(f"{API}/play/library").json()["modules"] if m["id"] == mid)["cover"] is None

        ws_reapplied = src.patch(
            f"{API}/modules/{mid}",
            json={"expected_revision": ws_cleared["module"]["revision"], "cover_ref": cover2["id"]},
        ).json()
        assert ws_reapplied["module"]["cover_ref"] == cover2["id"]
        ws_cleared2 = src.patch(
            f"{API}/modules/{mid}",
            json={"expected_revision": ws_reapplied["module"]["revision"], "clear_cover": True},
        ).json()
        assert ws_cleared2["module"]["cover_ref"] is None and ws_cleared2["cover"] is None

        # Exporting v1 packages cover #1 (not cover #2).
        v1_pkg = src.get(f"{API}/module-versions/{v1['id']}/package")
        assert v1_pkg.status_code == 200, v1_pkg.text
        v1_zip = v1_pkg.content
        with zipfile.ZipFile(io.BytesIO(v1_zip)) as zf:
            names = set(zf.namelist())
            assert f"assets/{cover1['id']}" in names
            assert f"assets/{cover2['id']}" not in names

    # Importing v1 ZIP into a clean workspace projects cover #1 onto workspace and lobby card.
    with client_for(tmp_path / "dst") as dst:
        imported_res = dst.post(
            f"{API}/modules/import",
            files={"file": ("snow-watch.fireside.zip", v1_zip, "application/zip")},
        )
        assert imported_res.status_code == 201, imported_res.text
        imported = imported_res.json()
        assert imported["module"]["cover_ref"] is not None
        assert imported["cover"]["key"] == cover1["key"]

        dst_lib = dst.get(f"{API}/play/library").json()
        dst_card = next(m for m in dst_lib["modules"] if m["id"] == imported["module"]["id"])
        assert dst_card["cover"]["key"] == cover1["key"]
        rendition = dst.get(f"{API}/media/img/{dst_card['cover']['key']}/medium.webp")
        assert rendition.status_code == 200 and rendition.headers["content-type"] == "image/webp"


def test_bundled_sample_cover_projects_before_and_after_install_and_rejects_broken_manifest(tmp_path, monkeypatch):
    """A bundled sample declaring cover_ref serves WebP covers pre-install (without workspace blobs) and post-install."""
    private_root = tmp_path / "private_samples"
    good_dir = private_root / "play" / "lantern-pier"
    (good_dir / "assets").mkdir(parents=True)
    cover_bytes = png_bytes((18, 92, 84), size=(960, 540))
    (good_dir / "assets" / "cover.png").write_bytes(cover_bytes)
    (good_dir / "module.md").write_text(
        "---\n"
        "title: Lantern Pier\n"
        "description: Fog lifts from the old jetty.\n"
        "license: CC-BY-4.0\n"
        "cover_ref: assets/cover.png\n"
        "assets:\n"
        "  assets/cover.png:\n"
        "    name: cover.png\n"
        "    mime: image/png\n"
        "    role: cover\n"
        "---\n\n"
        "The pier bell rings twice.\n",
        encoding="utf-8",
    )
    (good_dir / "Mara.md").write_text(
        "---\nname: Mara\ntype: character\nsummary: Pier watch\nmeta:\n  seat: player\n---\nKeeps the tide lantern.\n",
        encoding="utf-8",
    )

    broken_dir = private_root / "play" / "broken-cover"
    broken_dir.mkdir(parents=True)
    (broken_dir / "module.md").write_text(
        "---\n"
        "title: Broken Cover\n"
        "description: Missing cover file.\n"
        "cover_ref: assets/missing.png\n"
        "---\n\n"
        "A broken manifest.\n",
        encoding="utf-8",
    )
    (broken_dir / "Mara.md").write_text(
        "---\nname: Mara\ntype: character\nsummary: Watch\nmeta:\n  seat: player\n---\nWatcher.\n",
        encoding="utf-8",
    )

    monkeypatch.setenv("FIRESIDE_PRIVATE_SAMPLES", str(private_root))

    with client_for(tmp_path / "home") as host:
        # Before install: SampleOut projects cover ImageView and serves WebP without creating workspace blobs.
        lib_before = host.get(f"{API}/play/library").json()
        samples_before = {item["name"]: item for item in lib_before["samples"]}
        assert samples_before["spring-pavilion"]["cover"] is None
        assert samples_before["broken-cover"]["cover"] is None

        lantern_before = samples_before["lantern-pier"]
        assert lantern_before["module_id"] is None
        assert lantern_before["cover"] is not None
        pre_key = lantern_before["cover"]["key"]
        assert (lantern_before["cover"]["width"], lantern_before["cover"]["height"]) == (960, 540)

        for variant in ("thumb", "medium", "wide"):
            res = host.get(f"{API}/media/img/{pre_key}/{variant}.webp")
            assert res.status_code == 200 and res.headers["content-type"] == "image/webp"
            with Image.open(io.BytesIO(res.content)) as rendered:
                assert rendered.format == "WEBP"

        # Workspace blob store stays untouched before installation (zero orphans / zero blobs).
        gc_before = host.post(f"{API}/media/gc", params={"dry_run": "true"}).json()
        assert gc_before["scanned"] == 0 and gc_before["orphans"] == 0

        # Broken sample manifest degrades gracefully in lobby listing but fails strict installation.
        assert host.post(f"{API}/play/samples/broken-cover").status_code == 400

        # Installing the valid sample binds cover_ref, preserves the exact content digest, and tracks references.
        installed = host.post(f"{API}/play/samples/lantern-pier")
        assert installed.status_code == 201, installed.text
        sample_out = installed.json()
        assert sample_out["cover"] is not None and sample_out["cover"]["key"] == pre_key

        ws = host.get(f"{API}/modules/{sample_out['module_id']}").json()
        cover_id = ws["module"]["cover_ref"]
        assert cover_id and cover_id.startswith("med_")
        assert ws["cover"]["key"] == pre_key

        lib_after = host.get(f"{API}/play/library").json()
        card = next(m for m in lib_after["modules"] if m["id"] == sample_out["module_id"])
        assert card["cover"]["key"] == pre_key
        refs = host.get(f"{API}/media/{cover_id}/references").json()
        assert refs["module_cover_ids"] == [sample_out["module_id"]]
        assert refs["module_version_ids"] == [sample_out["module_version_id"]]
        assert host.delete(f"{API}/media/{cover_id}", params={"purge": "true"}).status_code == 409

        # Deleting the installed sample module releases cover refs for clean purge and GC.
        assert host.delete(f"{API}/modules/{sample_out['module_id']}").status_code == 204
        assert host.delete(f"{API}/media/{cover_id}", params={"purge": "true"}).status_code == 204
        gc_after = host.post(f"{API}/media/gc", params={"dry_run": "false"}).json()
        assert gc_after["orphans"] == 1 and gc_after["freed_bytes"] > 0
