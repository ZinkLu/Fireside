"""End-to-end HTTP tests for module covers, frozen versions, strict ZIPs, media lifecycle, and bundled samples."""

from __future__ import annotations

import io
import zipfile

import pytest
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
        assert (
            next(m for m in src.get(f"{API}/play/library").json()["modules"] if m["id"] == mid)["cover"]
            == cover2["image"]
        )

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


@pytest.mark.parametrize("with_page", [False, True])
def test_bundled_sample_cover_projects_before_and_after_install_and_rejects_broken_manifest(
    tmp_path, monkeypatch, with_page
):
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

    if with_page:
        manifest = good_dir / "module.md"
        manifest.write_text(
            manifest.read_text()
            .replace("cover_ref: assets/cover.png", "front_page: Public/Opening.md")
            .replace("    role: cover", "    role: cover\n    stage_frame: {x: 200, y: 10, width: 300, height: 480}"),
            encoding="utf-8",
        )
        (good_dir / "Public").mkdir()
        (good_dir / "Public" / "Opening.md").write_text(
            "---\ntype: text\navatar_ref: assets/cover.png\n---\n\n# Arrivals\n\nThe **boat** waits for you.",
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
        assert samples_before["broken-cover"]["cover"] is None

        lantern_before = samples_before["lantern-pier"]
        assert lantern_before["module_id"] is None
        assert lantern_before["cover"] is not None
        if with_page:
            assert lantern_before["description"] == "The boat waits for you."
            assert lantern_before["cover"]["stage_frame"] == {"x": 200, "y": 10, "width": 300, "height": 480}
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
        assert sample_out["cover"] == lantern_before["cover"]
        assert sample_out["description"] == lantern_before["description"]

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


def test_public_title_page_body_images_and_crop_freeze_together_across_edits_and_export(tmp_path):
    from tests.test_authoring import edit_body

    def library_card(client, mid):
        return next(card for card in client.get(f"{API}/play/library").json()["modules"] if card["id"] == mid)

    lead = "Our last ferry sailed in silence."
    private = "A lantern burns in the pass."
    with client_for(tmp_path / "editions") as src:
        ws = _create_ready_module(src)
        mid, wid, page = ws["module"]["id"], ws["world"]["id"], ws["module"]["front_page_id"]
        cover = _upload_image(src, wid, (100, 68, 90))
        inline = _upload_image(src, wid, (20, 80, 40), name="jetty.png", role="reference")
        gm_art = _upload_image(src, wid, (120, 30, 20), name="gm.png", role="reference")
        first = {"x": 21, "y": 43, "width": 870, "height": 370}
        second = {"x": 300, "y": 10, "width": 318, "height": 490}
        src.patch(f"{API}/media/{cover['id']}", json={"stage_frame": first}).raise_for_status()
        src.patch(f"{API}/entities/{page}", json={"avatar_ref": cover["id"]}).raise_for_status()
        gm = src.post(f"{API}/worlds/{wid}/entities", json={"name": "GM notebook"}).json()
        edit_body(src, gm["id"], f"The spy sits at the stern.\n\n![evidence](asset:{gm_art['id']})")
        mara = next(e for e in src.get(f"{API}/worlds/{wid}/entities").json() if e["name"] == "Mara")
        edit_body(src, mara["id"], "Mara stole the cargo.")
        body = f"# On the quay\n\nOur last **ferry** sailed in silence.\n\n![The old jetty](asset:{inline['id']})\n\n> Meet us at dusk."
        edit_body(src, page, body)
        draft = src.get(f"{API}/modules/{mid}/front-page").json()
        assert draft["description"] == lead and set(draft["images"]) == {inline["id"]}
        assert draft["seed"].strip() == body and draft["cover"]["stage_frame"] == first
        assert src.patch(f"{API}/entities/{page}", json={"avatar_ref": "med_missing"}).status_code == 400
        assert src.delete(f"{API}/entities/{page}").status_code == 400
        assert src.patch(f"{API}/entities/{page}", json={"doc_type": "character"}).status_code == 400
        v1 = src.post(f"{API}/modules/{mid}/versions", json={}).json()["id"]

        src.patch(f"{API}/media/{cover['id']}", json={"stage_frame": second}).raise_for_status()
        edit_body(src, page, "The second ferry sailed at noon.")
        card = library_card(src, mid)
        assert card["seed"] == lead and card["cover"]["stage_frame"] == first
        v2 = src.post(f"{API}/modules/{mid}/versions", json={}).json()["id"]
        assert v1 != v2 and library_card(src, mid)["cover"]["stage_frame"] == second
        lobby = src.get(f"{API}/module-versions/{v1}/lobby")
        assert {k: lobby.json()[k] for k in draft} == draft
        for excluded in (private, gm["name"], gm_art["id"], "spy sits", "stole the cargo"):
            assert excluded not in lobby.text and excluded not in str(card)
        prefix = f"{API}/media/img/{cover['key']}/stage"
        image = src.get(f"{prefix}-21-43-870-370.webp")
        image.raise_for_status()
        assert Image.open(io.BytesIO(image.content)).size == (870, 370)
        assert src.get(f"{prefix}-21-43-868-370.webp").status_code == 404
        edit_body(src, page, "")
        assert src.get(f"{API}/modules/{mid}/front-page").json()["seed"] == ""
        package = src.get(f"{API}/module-versions/{v1}/package").content
        with zipfile.ZipFile(io.BytesIO(package)) as archive:
            assert private in archive.read("module.md").decode()

    with client_for(tmp_path / "new-home") as dst:
        restored = dst.post(f"{API}/modules/import", files={"file": ("quay.zip", package, "application/zip")})
        restored.raise_for_status()
        ws = restored.json()
        lobby = dst.get(f"{API}/module-versions/{ws['latest_version']['id']}/lobby").json()
        assert lobby["description"] == lead and lobby["cover"]["stage_frame"] == first
        assert lobby["cover"]["key"] == cover["key"] and ws["module"]["seed"] == private
        assert len(lobby["images"]) == 1
        image_id, view = next(iter(lobby["images"].items()))
        assert image_id != inline["id"] and view["key"] == inline["key"]
        assert lobby["seed"].strip() == body.replace(inline["id"], image_id)
        assert dst.get(f"{API}/media/img/{view['key']}/medium.webp").status_code == 200


def test_legacy_package_never_promotes_similarly_named_private_documents(client):
    from tests.test_authoring import edit_body

    def package(front=""):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr("module.md", f"---\ntitle: Old harbor\n{front}---\n\nThe old public invitation.")
            archive.writestr(
                "Title Page.md", "---\naliases: [Title Page 2]\n---\n# GM solution\n\nThe saboteur is the ferryman."
            )
            archive.writestr("Cast/Mara.md", "---\ntype: character\nmeta: {seat: player}\n---\nA secret oath.")
        return data.getvalue()

    def install(data):
        return client.post(f"{API}/modules/import", files={"file": ("harbor.zip", data, "application/zip")})

    for invalid in ["Cast/Mara.md", "Missing.md"]:
        assert install(package(f"front_page: {invalid}\n")).status_code == 400
    legacy = install(package())
    legacy.raise_for_status()
    ws = legacy.json()
    page = ws["module"]["front_page_id"]
    assert ws["module"]["seed"] == "The old public invitation."
    assert client.get(f"{API}/entities/{page}").json()["name"] == "Title Page 3"
    lobby = client.get(f"{API}/module-versions/{ws['latest_version']['id']}/lobby")
    assert lobby.json()["seed"] == ws["module"]["seed"] and lobby.json()["cover"] is None
    assert "saboteur" not in lobby.text and "secret oath" not in lobby.text
    edit_body(client, page, "An invitation rewritten by the author.")
    version = client.post(f"{API}/modules/{ws['module']['id']}/versions", json={}).json()
    saved = client.get(f"{API}/module-versions/{version['id']}/package")
    restored = install(saved.content).json()
    opening = client.get(f"{API}/module-versions/{restored['latest_version']['id']}/lobby")
    assert opening.json()["seed"] == "An invitation rewritten by the author."
    assert restored["module"]["seed"] == "The old public invitation."
    assert "saboteur" not in opening.text
