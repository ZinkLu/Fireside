"""End-to-end integration tests for Spring Pavilion bundled artwork, packaging, media refs, and table projection."""

from __future__ import annotations

import io
import zipfile
from hashlib import sha256

import pytest
from PIL import Image

from fireside_docs.body_images import ARCHIVE_PREFIX, extract_body_images
from fireside_kernel.front_matter import split_front_matter
from fireside_samples.play import load_play_sample
from fireside_media.variants import face_boxes_of
from fireside_models.media import FaceFocus
from fireside_authoring.markdown.entry import file_text
from fireside_authoring.markdown.module import parse_module_files
from tests.test_rules_restart import client_for

API = "/api/v1"

PATIENT_PORTRAIT = "assets/C07-shen-ping.png"
PORTRAIT_PATHS = (
    "assets/C01-ma-changshun.png",
    "assets/C02-fang-xiaoman.png",
    "assets/C03-feng-erniang.png",
    "assets/C04-he-qi.png",
    "assets/C05-jin-degui.png",
    "assets/C06-jiang-wenxiu.png",
    PATIENT_PORTRAIT,
    "assets/C08-ya-huoji.png",
    "assets/C09-du-zhili.png",
    "assets/C10-zhao-si.png",
    "assets/C11-fur-carter.png",
)
LOCATION_PAIRS = (
    ("assets/L01-spring-pavilion-default.png", "assets/L02-spring-pavilion-after-fight.png"),
    ("assets/L03-shen-residence-default.png", "assets/L04-shen-residence-empty-sickroom.png"),
    ("assets/L05-old-wooden-pavilion-default.png", "assets/L06-old-wooden-pavilion-negotiation.png"),
)


def _layout(by_name):
    return next(doc for doc in by_name.values() if doc["doc_type"] == "table_ui")


def _pixel_digest(data: bytes) -> bytes:
    """Installation strips image metadata. Compare decoded colors and alpha across the archive boundary."""
    with Image.open(io.BytesIO(data)) as source:
        return sha256(source.convert("RGBA").tobytes()).digest()


def _sample_catalog():
    """Derive Spring Pavilion document names and body-image labels from the bundled sample Markdown."""
    sample = load_play_sample("spring-pavilion")
    content = parse_module_files(sample.files).content
    by_avatar = {doc.avatar_ref: doc for doc in content.entities if doc.avatar_ref}
    characters = {path: by_avatar[path].name for path in PORTRAIT_PATHS}
    locations: dict[str, tuple[str, str]] = {}
    for default_path, alt_path in LOCATION_PAIRS:
        doc = by_avatar[default_path]
        (body_img,) = extract_body_images(doc.body_markdown, prefix=ARCHIVE_PREFIX)
        assert f"{ARCHIVE_PREFIX}{body_img.asset_id}" == alt_path
        locations[default_path] = (doc.name, body_img.alt)
    return sample, characters, locations


def _claim_seat(client, game_id: str, seat_id: str, display_name: str) -> dict[str, str]:
    invite = client.post(f"{API}/games/{game_id}/seats/{seat_id}/invites", json={}).json()
    token = client.post(
        f"{API}/invites/{invite['url'].rsplit('/', 1)[-1]}/claim", json={"display_name": display_name}
    ).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _legacy_sample(sample):
    """Use the original catalog description, coverless opening and nine portrait slots for older edition fixtures."""
    sources = dict(sample.files)
    manifest, premise = split_front_matter("module.md", sources["module.md"])
    title_path = manifest.pop("front_page")
    sources.pop(title_path)
    manifest["tree_order"].remove(title_path)
    layout = next(path for path, text in sources.items() if "type: table_ui" in text)
    layout_meta, _ = split_front_matter(layout, sources.pop(layout))
    manifest["tree_order"].remove(layout)
    added = {*layout_meta["meta"]["assets"].values(), sample.spec.cover_ref, *PORTRAIT_PATHS[-2:]}
    for path in added:
        del manifest["assets"][path]
    patient = manifest["assets"][PATIENT_PORTRAIT]
    patient.pop("stage_frame")
    patient["focus"] = {"x": 335, "y": 175, "s": 360}
    sources["module.md"] = file_text(manifest, premise)
    for path, source in sample.files:
        front, body = split_front_matter(path, source)
        if front.get("avatar_ref") in PORTRAIT_PATHS[-2:]:
            if front.pop("avatar_ref") == PORTRAIT_PATHS[-1]:
                front["aliases"] = front["aliases"][:3]
            sources[path] = file_text(front, body)
    return sample.model_copy(
        update={
            "spec": sample.spec.model_copy(update={"description": manifest["description"], "cover_ref": None}),
            "files": list(sources.items()),
            "asset_files": {path: data for path, data in sample.asset_files.items() if path not in added},
        }
    )


def test_spring_pavilion_install_renditions_zip_round_trip_and_strict_validation(tmp_path):
    """The bundled title page, illustrations and cast keep their pixels and framing through a portable release."""
    raw_sample, char_names, locations = _sample_catalog()
    illustrated_chars = tuple(char_names.values())
    location_labels = dict(locations.values())
    opening_places = [locations[path][0] for path, _ in LOCATION_PAIRS[:2]]

    with client_for(tmp_path / "src") as src:
        installed = src.post(f"{API}/play/samples/spring-pavilion")
        assert installed.status_code == 201, installed.text
        sample_info = installed.json()
        module_id = sample_info["module_id"]
        version_id = sample_info["module_version_id"]

        workspace = src.get(f"{API}/modules/{module_id}").json()
        entities = src.get(f"{API}/worlds/{workspace['world']['id']}/entities").json()
        by_name = {doc["name"]: doc for doc in entities}

        # Every character, including the shared carters, has a distinct portrait.
        portrait_ids: dict[str, str] = {}
        portrait_faces: dict[str, str] = {}
        portrait_keys: dict[str, str] = {}
        portrait_frames = {}
        for path, name in char_names.items():
            avatar_id = by_name[name]["avatar_ref"]
            assert avatar_id and avatar_id.startswith("med_"), (name, avatar_id)
            media = src.get(f"{API}/media/{avatar_id}").json()
            assert media["role"] == "portrait"
            assert media["provenance"]["kind"] == "sample"
            width, height = media["width"], media["height"]
            assert (width, height) == ((1152, 1536) if path == PATIENT_PORTRAIT else (1086, 1448))
            assert media["focus"] is not None
            box = media["focus"]
            assert 0 <= box["x"] and 0 <= box["y"] and box["x"] + box["s"] <= width and box["y"] + box["s"] <= height
            face_variant = media["image"]["face"]
            assert face_variant == f"face-{box['x']}-{box['y']}-{box['s']}"
            res = src.get(f"{API}/media/img/{media['key']}/{face_variant}.webp")
            assert res.status_code == 200 and res.headers["content-type"] == "image/webp"
            with Image.open(io.BytesIO(res.content)) as out:
                assert (out.format, out.size) == ("WEBP", (256, 256))
            original = src.get(f"{API}/media/{avatar_id}/content")
            assert _pixel_digest(original.content) == _pixel_digest(raw_sample.asset_files[path])
            portrait_frames[name] = media["stage_frame"]
            with Image.open(io.BytesIO(original.content)) as master:
                assert master.mode == "RGBA"
                assert master.getchannel("A").getextrema() == (0, 255)
                # Every fixed and allowed face variant uses the same alpha-preserving pipeline.
                variants = [
                    "thumb",
                    "medium",
                    "wide",
                    *(f"face-{f.x}-{f.y}-{f.s}" for f in face_boxes_of(width, height, FaceFocus(**box))),
                ]
                if path.startswith(("assets/C07", "assets/C10", "assets/C11")):
                    frame = media["stage_frame"]
                    assert frame is not None
                    variants.append("stage-{x}-{y}-{width}-{height}".format(**frame))
                    if path == PATIENT_PORTRAIT:
                        # The standing master has clear margins. The dialogue crop keeps the face and both sleeves.
                        left, top, right, bottom = (
                            master.getchannel("A").point(lambda a: 255 if a > 127 else 0).getbbox()
                        )
                        assert 0 < left < right < width and 0 < top < bottom < height
                        assert frame["x"] < left < right < frame["x"] + frame["width"]
                        stage_bottom = frame["y"] + frame["height"]
                        assert frame["y"] <= box["y"] < top < box["y"] + box["s"] < stage_bottom < bottom
                for variant in variants:
                    rendition = src.get(f"{API}/media/img/{media['key']}/{variant}.webp")
                    assert rendition.status_code == 200
                    with Image.open(io.BytesIO(rendition.content)) as derived:
                        assert derived.mode == "RGBA", (name, variant)
                        alpha = derived.getchannel("A")
                        assert alpha.getextrema() == (0, 255), (name, variant)
                        assert sum(alpha.histogram()[1:255]) > 0, (name, variant)
            portrait_ids[name] = avatar_id
            portrait_faces[name] = face_variant
            portrait_keys[name] = media["key"]

        assert len(set(portrait_keys.values())) == 11

        # Verify all 3 default location avatars and 3 standalone alternate body images.
        location_avatar_ids: dict[str, str] = {}
        location_body_ids: dict[str, str] = {}
        location_keys: dict[str, tuple[str, str]] = {}
        for loc_name, alt_label in location_labels.items():
            doc = by_name[loc_name]
            default_id = doc["avatar_ref"]
            assert default_id and default_id.startswith("med_")
            assert "assets/" not in doc["body_markdown"]
            body_imgs = extract_body_images(doc["body_markdown"])
            assert [(img.alt, img.asset_id.startswith("med_")) for img in body_imgs] == [(alt_label, True)]
            alt_id = body_imgs[0].asset_id
            assert alt_id in doc["images"]
            for asset_id in (default_id, alt_id):
                media = src.get(f"{API}/media/{asset_id}").json()
                assert media["role"] == "scene"
                assert media["provenance"]["kind"] == "sample"
                assert (media["width"], media["height"]) == (1672, 941)
                for variant in ("medium", "wide"):
                    resp = src.get(f"{API}/media/img/{media['key']}/{variant}.webp")
                    assert resp.status_code == 200 and resp.headers["content-type"] == "image/webp"
            location_avatar_ids[loc_name] = default_id
            location_body_ids[loc_name] = alt_id
            location_keys[loc_name] = (
                src.get(f"{API}/media/{default_id}").json()["key"],
                src.get(f"{API}/media/{alt_id}").json()["key"],
            )

        page = next(doc for doc in entities if doc["id"] == workspace["module"]["front_page_id"])
        cover_id = page["avatar_ref"]
        all_asset_ids = {
            *_layout(by_name)["meta"]["assets"].values(),
            cover_id,
            *portrait_ids.values(),
            *location_avatar_ids.values(),
            *location_body_ids.values(),
        }
        assert len(all_asset_ids) == len(raw_sample.asset_files) == 21
        lobby = src.get(f"{API}/module-versions/{version_id}/lobby").json()
        assert lobby["description"] == raw_sample.spec.description
        assert lobby["cover"]["stage_frame"] and lobby["cover"] == workspace["cover"]
        assert lobby["seed"] == page["body_markdown"]
        assert set(lobby["images"]) == {location_avatar_ids[name] for name in opening_places}
        for path in ("assets/C09-du-zhili.png", "assets/C11-fur-carter.png"):
            assert char_names[path] not in lobby["seed"]
        assert workspace["module"]["seed"] != page["body_markdown"]
        assert len(lobby["seats"]) == 6
        for seat in lobby["seats"]:
            assert seat["avatar"] is not None
            assert seat["avatar"]["face"] == portrait_faces[seat["name"]]

        # Export portable ZIP and verify archive contents.
        exported = src.get(f"{API}/module-versions/{version_id}/package")
        assert exported.status_code == 200, exported.text
        archive_bytes = exported.content
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as zf:
            names = set(zf.namelist())
            bundled_assets = {name for name in names if name.startswith("assets/") and not name.endswith("/")}
            assert bundled_assets == {f"assets/{aid}" for aid in all_asset_ids}
            assert {_pixel_digest(zf.read(member)) for member in bundled_assets} == {
                _pixel_digest(data) for data in raw_sample.asset_files.values()
            }
            for loc_name, alt_label in location_labels.items():
                md_path = next(p for p in names if p.endswith(f"/{loc_name}.md"))
                md = zf.read(md_path).decode("utf-8")
                assert f"![{alt_label}](assets/{location_body_ids[loc_name]})" in md

    # Import exported ZIP into a completely empty workspace and verify exact remapping and metadata preservation.
    with client_for(tmp_path / "dst") as dst:
        imported_res = dst.post(
            f"{API}/modules/import",
            files={"file": ("spring-pavilion.fireside.zip", archive_bytes, "application/zip")},
        )
        assert imported_res.status_code == 201, imported_res.text
        imported = imported_res.json()
        dst_entities = dst.get(f"{API}/worlds/{imported['world']['id']}/entities").json()
        dst_by_name = {doc["name"]: doc for doc in dst_entities}

        dst_asset_ids: set[str] = set()
        for name in illustrated_chars:
            aid = dst_by_name[name]["avatar_ref"]
            assert aid and aid not in all_asset_ids
            media = dst.get(f"{API}/media/{aid}").json()
            assert media["key"] == portrait_keys[name]
            assert media["role"] == "portrait"
            assert media["image"]["face"] == portrait_faces[name]
            assert media["stage_frame"] == portrait_frames[name]
            assert media["provenance"]["kind"] == "imported"
            dst_asset_ids.add(aid)

        for loc_name, alt_label in location_labels.items():
            doc = dst_by_name[loc_name]
            default_id = doc["avatar_ref"]
            body_imgs = extract_body_images(doc["body_markdown"])
            assert len(body_imgs) == 1 and body_imgs[0].alt == alt_label
            alt_id = body_imgs[0].asset_id
            assert default_id not in all_asset_ids and alt_id not in all_asset_ids
            default_media = dst.get(f"{API}/media/{default_id}").json()
            alt_media = dst.get(f"{API}/media/{alt_id}").json()
            assert (default_media["key"], alt_media["key"]) == location_keys[loc_name]
            assert default_media["role"] == "scene" and alt_media["role"] == "scene"
            dst_asset_ids.update((default_id, alt_id))

        restored_page = next(doc for doc in dst_entities if doc["id"] == imported["module"]["front_page_id"])
        dst_asset_ids.update(_layout(dst_by_name)["meta"]["assets"].values())
        dst_asset_ids.add(restored_page["avatar_ref"])
        assert dst_asset_ids.isdisjoint(all_asset_ids) and len(dst_asset_ids) == len(all_asset_ids)
        restored = dst.get(f"{API}/module-versions/{imported['latest_version']['id']}/lobby").json()
        assert restored["cover"] == lobby["cover"] and restored["description"] == lobby["description"]
        mapped = lobby["seed"]
        for name in opening_places:
            mapped = mapped.replace(location_avatar_ids[name], dst_by_name[name]["avatar_ref"])
        assert restored["seed"] == mapped
        assert {view["key"] for view in restored["images"].values()} == {
            view["key"] for view in lobby["images"].values()
        }

        # Tampered ZIP with an extra dangling file in assets/ is rejected.
        tampered = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as z_in, zipfile.ZipFile(tampered, "w") as z_out:
            for info in z_in.infolist():
                z_out.writestr(info, z_in.read(info))
            z_out.writestr("assets/med_unused_extra", b"not-referenced")
        bad = dst.post(
            f"{API}/modules/import",
            files={"file": ("tampered.zip", tampered.getvalue(), "application/zip")},
        )
        assert bad.status_code == 400

    # Zipping the raw bundled sample folder directly also passes strict ZIP import when dnd5e_srd rules are installed.
    folder_zip = io.BytesIO()
    with zipfile.ZipFile(folder_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for rel_path, text in raw_sample.files:
            zf.writestr(rel_path, text.encode("utf-8"))
        for rel_path, blob in raw_sample.asset_files.items():
            zf.writestr(rel_path, blob)
    with client_for(tmp_path / "folder_import") as dst2:
        assert dst2.post(f"{API}/play/samples/sunken-belfry").status_code == 201
        res = dst2.post(
            f"{API}/modules/import",
            files={"file": ("folder.zip", folder_zip.getvalue(), "application/zip")},
        )
        assert res.status_code == 201, res.text


def test_spring_pavilion_media_refcount_purge_and_gc(tmp_path):
    """Title page, cast and location assets resist purge while live or frozen, then purge and GC once unused."""
    sample, char_names, locations = _sample_catalog()
    illustrated_chars = tuple(char_names.values())
    location_names = tuple(name for name, _ in locations.values())

    with client_for(tmp_path) as host:
        sample_info = host.post(f"{API}/play/samples/spring-pavilion").json()
        module_id = sample_info["module_id"]
        version_id = sample_info["module_version_id"]
        workspace = host.get(f"{API}/modules/{module_id}").json()
        entities = host.get(f"{API}/worlds/{workspace['world']['id']}/entities").json()
        by_name = {doc["name"]: doc for doc in entities}

        page = next(doc for doc in entities if doc["id"] == workspace["module"]["front_page_id"])
        avatar_assets = {by_name[name]["avatar_ref"] for name in (*illustrated_chars, *location_names, page["name"])}
        body_assets = {image.asset_id for doc in entities for image in extract_body_images(doc["body_markdown"])}
        all_assets = avatar_assets | body_assets | set(_layout(by_name)["meta"]["assets"].values())
        assert len(avatar_assets) == 15 and len(body_assets) == 5 and len(all_assets) == len(sample.asset_files)

        # Live + frozen references block purge for every avatar and body asset.
        for aid in avatar_assets:
            refs = host.get(f"{API}/media/{aid}/references").json()
            assert len(refs["entity_avatar_ids"]) == 1
            assert refs["module_version_ids"] == [version_id]
            blocked = host.delete(f"{API}/media/{aid}", params={"purge": "true"})
            assert blocked.status_code == 409 and blocked.json()["code"] == "E_MEDIA_IN_USE"

        for aid in body_assets:
            refs = host.get(f"{API}/media/{aid}/references").json()
            assert len(refs["entity_body_ids"]) == 1
            assert refs["module_version_ids"] == [version_id]
            blocked = host.delete(f"{API}/media/{aid}", params={"purge": "true"})
            assert blocked.status_code == 409 and blocked.json()["code"] == "E_MEDIA_IN_USE"

        # Clearing a live avatar still leaves the frozen version blocking purge.
        c01_name = char_names["assets/C01-ma-changshun.png"]
        c01_id = by_name[c01_name]["id"]
        c01_avatar = by_name[c01_name]["avatar_ref"]
        assert host.patch(f"{API}/entities/{c01_id}", json={"clear_avatar": True}).status_code == 200
        still_refs = host.get(f"{API}/media/{c01_avatar}/references").json()
        assert still_refs["entity_avatar_ids"] == []
        assert still_refs["module_version_ids"] == [version_id]
        assert host.delete(f"{API}/media/{c01_avatar}", params={"purge": "true"}).status_code == 409

        # Deleting the module removes all live and frozen references so every asset can be purged and GC'd.
        assert host.delete(f"{API}/modules/{module_id}").status_code == 204
        for aid in all_assets:
            assert host.delete(f"{API}/media/{aid}", params={"purge": "true"}).status_code == 204

        dry = host.post(f"{API}/media/gc", params={"dry_run": "true"}).json()
        assert dry["orphans"] == len(all_assets) and dry["freed_bytes"] > 0
        gc = host.post(f"{API}/media/gc", params={"dry_run": "false"}).json()
        assert gc["orphans"] == len(all_assets) and gc["freed_bytes"] > 0
        after = host.post(f"{API}/media/gc", params={"dry_run": "true"}).json()
        assert after["orphans"] == 0


def test_spring_pavilion_story_table_visuals_and_viewer_isolation(tmp_path):
    """Story Table projects Spring Pavilion portraits, locations, body images, fallbacks, and viewer-scoped visibility."""
    _, char_names, locations = _sample_catalog()
    pc1_name = char_names["assets/C01-ma-changshun.png"]
    pc2_name = char_names["assets/C02-fang-xiaoman.png"]
    spring_name, spring_alt_label = locations["assets/L01-spring-pavilion-default.png"]
    shen_name, shen_alt_label = locations["assets/L03-shen-residence-default.png"]
    pavilion_name, pavilion_alt_label = locations["assets/L05-old-wooden-pavilion-default.png"]

    with client_for(tmp_path) as host:
        sample_info = host.post(f"{API}/play/samples/spring-pavilion").json()
        version_id = sample_info["module_version_id"]
        lobby = host.get(f"{API}/module-versions/{version_id}/lobby").json()
        by_seat_name = {seat["name"]: seat["entity_id"] for seat in lobby["seats"]}

        game = host.post(
            f"{API}/module-versions/{version_id}/games",
            json={
                "seats": [
                    {"occupant": "me", "role": "gm"},
                    {"entity_id": by_seat_name[pc1_name], "occupant": "open"},
                    {"entity_id": by_seat_name[pc2_name], "occupant": "open"},
                ]
            },
        ).json()
        gid = game["id"]
        seats = {s["name"]: s for s in game["seats"]}
        pc1_hdrs = _claim_seat(host, gid, seats[pc1_name]["id"], "Player One")
        pc2_hdrs = _claim_seat(host, gid, seats[pc2_name]["id"], "Player Two")

        # GM Book exposes all 3 alternate body images and marks all 3 locations as has_avatar & has_image.
        assert host.get(f"{API}/games/{gid}/book", headers=pc1_hdrs).status_code == 403
        book = host.get(f"{API}/games/{gid}/book").json()
        book_by_name = {entry["name"]: entry for entry in book["entries"]}
        assert len(book["images"]) == 5
        for loc_name, alt_label in locations.values():
            entry = book_by_name[loc_name]
            assert entry["has_avatar"] is True and entry["has_image"] is True
            alt_id = extract_body_images(entry["body_markdown"])[0].asset_id
            assert alt_id in book["images"]
            assert alt_label in entry["body_markdown"]

        # Put only PC1 on scene (PC2 is away) and open on Spring Pavilion default image.
        res = host.post(
            f"{API}/games/{gid}/scene",
            json={
                "title": spring_name,
                "time": "First Watch",
                "place": spring_name,
                "members": [seats[pc1_name]["id"]],
            },
        )
        assert res.status_code == 200, res.text
        spring_doc_id = book_by_name[spring_name]["id"]
        spring_alt_id = extract_body_images(book_by_name[spring_name]["body_markdown"])[0].asset_id
        shen_doc_id = book_by_name[shen_name]["id"]
        shen_alt_id = extract_body_images(book_by_name[shen_name]["body_markdown"])[0].asset_id
        pavilion_doc_id = book_by_name[pavilion_name]["id"]
        pavilion_alt_id = extract_body_images(book_by_name[pavilion_name]["body_markdown"])[0].asset_id

        pc1_view = host.get(f"{API}/games/{gid}", headers=pc1_hdrs).json()
        pc2_view = host.get(f"{API}/games/{gid}", headers=pc2_hdrs).json()
        assert pc1_view["scene_place"] == spring_doc_id and pc1_view["scene_image"] is None
        assert spring_doc_id in pc1_view["images"]
        assert spring_alt_id not in pc1_view["images"]
        # Away viewer receives no scene place, no scene image, and no on-scene cast portraits.
        assert pc2_view["scene_place"] is None and pc2_view["scene_image"] is None
        assert spring_doc_id not in pc2_view["images"]
        assert seats[pc1_name]["entity_id"] not in pc2_view["images"]
        assert seats[pc2_name]["entity_id"] in pc2_view["images"]

        # The GM can use a public alias for an unseated NPC without leaking the shared document's name.
        merchant = char_names["assets/C09-du-zhili.png"]
        patient = char_names[PATIENT_PORTRAIT]
        guard = char_names["assets/C10-zhao-si.png"]
        carter = char_names["assets/C11-fur-carter.png"]
        occupation = book_by_name[carter]["aliases"][-1]
        speakers = (
            (book_by_name[merchant]["aliases"][0], merchant),
            (book_by_name[patient]["aliases"][0], patient),
            (guard, guard),
            (occupation, carter),
        )
        for public, _ in speakers:
            host.post(f"{API}/games/{gid}/npc-lines", json={"name": public, "speech": "Excuse me."}).raise_for_status()
        host.post(
            f"{API}/games/{gid}/npc-lines", json={"name": "Traveler", "speech": "Good evening."}
        ).raise_for_status()
        pc1_after_npc = host.get(f"{API}/games/{gid}", headers=pc1_hdrs).json()
        pc2_after_npc = host.get(f"{API}/games/{gid}", headers=pc2_hdrs).json()
        for _, private in speakers:
            assert book_by_name[private]["id"] in pc1_after_npc["images"]
            assert book_by_name[private]["id"] not in pc2_after_npc["images"]
        events = host.get(f"{API}/games/{gid}/events", headers=pc1_hdrs).json()["events"]
        voices = {e["detail"]["voice"]: e["detail"].get("doc") for e in events if e["kind"] == "speech"}
        assert voices[occupation] == book_by_name[carter]["id"] and not voices["Traveler"]
        assert carter not in str(events)

        # Switch through all 3 alternate body images by descriptive label.
        for place, label, expected_doc, expected_img in (
            (None, spring_alt_label, spring_doc_id, spring_alt_id),
            (shen_name, shen_alt_label, shen_doc_id, shen_alt_id),
            (pavilion_name, pavilion_alt_label, pavilion_doc_id, pavilion_alt_id),
        ):
            payload: dict[str, object] = {"image": label}
            if place is not None:
                payload["place"] = place
            step = host.post(f"{API}/games/{gid}/scene", json=payload)
            assert step.status_code == 200, step.text
            pc1_step = host.get(f"{API}/games/{gid}", headers=pc1_hdrs).json()
            pc2_step = host.get(f"{API}/games/{gid}", headers=pc2_hdrs).json()
            assert pc1_step["scene_place"] == expected_doc
            assert pc1_step["scene_image"] == expected_img
            assert expected_img in pc1_step["images"]
            assert pc2_step["scene_place"] is None and pc2_step["scene_image"] is None
            assert expected_doc not in pc2_step["images"] and expected_img not in pc2_step["images"]

        # Guest cannot download private original /content endpoint (403).
        assert host.get(f"{API}/media/{spring_alt_id}/content", headers=pc1_hdrs).status_code == 403
        assert host.get(f"{API}/media/{spring_alt_id}/content").status_code == 200


def test_spring_pavilion_upgrades_from_unillustrated_v7_in_place_preserving_existing_game(tmp_path, monkeypatch):
    """A factory v7 install gains the current artwork in place while its open game stays frozen."""
    from fireside_samples.service import installs as samples
    from tests.test_game_routes import open_game

    sample, char_names, locations = _sample_catalog()
    sample = _legacy_sample(sample)
    illustrated_chars = tuple(char_names.values())
    location_names = tuple(name for name, _ in locations.values())
    plain_files = []
    for path, source in sample.files:
        front, body = split_front_matter(path, source)
        front.pop("assets", None)
        front.pop("avatar_ref", None)
        lines = [line for line in body.splitlines() if not line.startswith("![")]
        plain_files.append((path, file_text(front, "\n".join(lines).rstrip() + "\n")))

    with monkeypatch.context() as old:
        old.setattr(samples, "SAMPLE_VERSION", "7")
        old.setattr(
            samples,
            "load_play_sample",
            lambda name: sample.model_copy(update={"files": plain_files, "asset_files": {}}),
        )
        with client_for(tmp_path) as host:
            v7 = host.post(f"{API}/play/samples/spring-pavilion").json()
            v7_lobby = host.get(f"{API}/module-versions/{v7['module_version_id']}/lobby").json()
            assert all(seat["avatar"] is None for seat in v7_lobby["seats"])
            v7_game = open_game(host, v7["module_version_id"], human_gm=True)

    with client_for(tmp_path) as host:
        current = {s["name"]: s for s in host.get(f"{API}/play/library").json()["samples"]}["spring-pavilion"]
        assert current["module_id"] == v7["module_id"]
        assert current["module_version_id"] != v7["module_version_id"]
        lobby = host.get(f"{API}/module-versions/{current['module_version_id']}/lobby").json()
        assert all(seat["avatar"] is not None for seat in lobby["seats"])
        ws = host.get(f"{API}/modules/{current['module_id']}").json()
        docs = {doc["name"]: doc for doc in host.get(f"{API}/worlds/{ws['world']['id']}/entities").json()}
        assert all(docs[name]["avatar_ref"] for name in illustrated_chars)
        assert all(len(extract_body_images(docs[name]["body_markdown"])) == 1 for name in location_names)
        # Existing v7 game remains on its frozen v7 version with no unexpected mutations.
        old_view = host.get(f"{API}/games/{v7_game['id']}").json()
        assert old_view["module_version_id"] == v7["module_version_id"]
        assert old_view["images"] == {}


def test_transparent_portrait_upgrade_keeps_existing_games_frozen(tmp_path, monkeypatch):
    """A v8 factory install gains alpha on restart while an open table keeps its opaque media."""
    from fireside_samples.service import installs as samples
    from tests.test_game_routes import open_game

    sample = _legacy_sample(load_play_sample("spring-pavilion"))
    opaque_assets = dict(sample.asset_files)
    for path in PORTRAIT_PATHS[:-2]:
        with Image.open(io.BytesIO(opaque_assets[path])) as source:
            opaque = Image.new("RGB", source.size, (250, 245, 235))
            opaque.paste(source, mask=source.getchannel("A"))
            data = io.BytesIO()
            opaque.save(data, format="PNG")
            opaque_assets[path] = data.getvalue()

    with monkeypatch.context() as old:
        old.setattr(samples, "SAMPLE_VERSION", "8")
        old.setattr(samples, "load_play_sample", lambda name: sample.model_copy(update={"asset_files": opaque_assets}))
        with client_for(tmp_path) as host:
            installed = host.post(f"{API}/play/samples/spring-pavilion").json()
            lobby = host.get(f"{API}/module-versions/{installed['module_version_id']}/lobby").json()
            opaque_keys = {seat["avatar"]["key"] for seat in lobby["seats"]}
            game = open_game(host, installed["module_version_id"], human_gm=True)
            old_images = host.get(f"{API}/games/{game['id']}").json()["images"]

    with client_for(tmp_path) as host:
        current = next(
            item for item in host.get(f"{API}/play/library").json()["samples"] if item["name"] == "spring-pavilion"
        )
        assert current["module_id"] == installed["module_id"]
        assert current["module_version_id"] != installed["module_version_id"]
        lobby = host.get(f"{API}/module-versions/{current['module_version_id']}/lobby").json()
        assert not opaque_keys.intersection(seat["avatar"]["key"] for seat in lobby["seats"])
        frozen = host.get(f"{API}/games/{game['id']}").json()
        assert frozen["module_version_id"] == installed["module_version_id"]
        assert frozen["images"] == old_images


@pytest.mark.parametrize("edit_opening", [False, True], ids=["factory", "adapted"])
def test_v9_title_page_upgrade_preserves_drafts_and_played_editions(tmp_path, monkeypatch, edit_opening):
    from fireside_samples.service import installs as samples
    from tests.test_authoring import edit_body
    from tests.test_game_routes import open_game

    old_sample = _legacy_sample(load_play_sample("spring-pavilion"))
    with monkeypatch.context() as old:
        old.setattr(samples, "SAMPLE_VERSION", "9")
        old.setattr(samples, "load_play_sample", lambda name: old_sample)
        with client_for(tmp_path) as host:
            installed = host.post(f"{API}/play/samples/spring-pavilion").json()
            old_version, old_module = installed["module_version_id"], installed["module_id"]
            opening = host.get(f"{API}/module-versions/{old_version}/lobby").json()
            assert opening["cover"] is None and not opening["images"]
            game = open_game(host, old_version, human_gm=True)
            page_id = host.get(f"{API}/modules/{old_module}").json()["module"]["front_page_id"]
            if edit_opening:
                edit_body(host, page_id, "The innkeeper saved us a place.")

    with client_for(tmp_path) as host:
        current = next(s for s in host.get(f"{API}/play/library").json()["samples"] if s["name"] == "spring-pavilion")
        assert (current["module_id"] != old_module) == edit_opening
        assert current["module_version_id"] != old_version
        new_lobby = host.get(f"{API}/module-versions/{current['module_version_id']}/lobby").json()
        assert new_lobby["cover"] and len(new_lobby["images"]) == 2
        assert host.get(f"{API}/module-versions/{old_version}/lobby").json() == opening
        assert host.get(f"{API}/games/{game['id']}").json()["module_version_id"] == old_version
        if edit_opening:
            assert (
                host.get(f"{API}/entities/{page_id}").json()["body_markdown"].strip()
                == "The innkeeper saved us a place."
            )
        else:
            assert host.get(f"{API}/entities/{page_id}").json()["body_markdown"] == new_lobby["seed"]


def test_v12_game_keeps_its_speaker_art_after_the_factory_upgrade(tmp_path, monkeypatch):
    from fireside_samples.service import installs as samples
    from tests.test_game_routes import open_game

    sample, characters, _ = _sample_catalog()
    sources = dict(sample.files)
    front, body = split_front_matter("module.md", sources["module.md"])
    front["assets"][PATIENT_PORTRAIT].update(
        focus={"x": 392, "y": 112, "s": 302}, stage_frame={"x": 0, "y": 74, "width": 1086, "height": 1342}
    )
    sources["module.md"] = file_text(front, body)
    # A distinct blob at the retired master's dimensions exercises the old frame without bundling old art.
    old_png = io.BytesIO()
    Image.new("RGBA", (1086, 1448), "gray").save(old_png, format="PNG")
    assets = {**sample.asset_files, PATIENT_PORTRAIT: old_png.getvalue()}
    previous = sample.model_copy(update={"files": list(sources.items()), "asset_files": assets})

    def speak(host, version):
        game = open_game(host, version, human_gm=True, key=version)
        reply = host.post(
            f"{API}/games/{game['id']}/npc-lines", json={"name": characters[PATIENT_PORTRAIT], "speech": "Sit down."}
        )
        reply.raise_for_status()
        book = host.get(f"{API}/games/{game['id']}/book").json()
        patient = next(doc["id"] for doc in book["entries"] if doc["name"] == characters[PATIENT_PORTRAIT])
        return game["id"], patient, reply.json()["images"][patient]

    with monkeypatch.context() as old:
        old.setattr(samples, "SAMPLE_VERSION", "12")
        old.setattr(samples, "load_play_sample", lambda name: previous)
        with client_for(tmp_path) as host:
            installed = host.post(f"{API}/play/samples/spring-pavilion").json()
            old_game, old_patient, old_view = speak(host, installed["module_version_id"])
            assert old_view["face"] == "face-392-112-302"

    with client_for(tmp_path) as host:
        current = next(s for s in host.get(f"{API}/play/library").json()["samples"] if s["name"] == "spring-pavilion")
        assert current["module_id"] == installed["module_id"]
        assert current["module_version_id"] != installed["module_version_id"]
        _, patient, new_view = speak(host, current["module_version_id"])
        assert patient == old_patient
        assert new_view["key"] != old_view["key"]
        assert new_view["face"] != old_view["face"] and new_view["stage_frame"] != old_view["stage_frame"]
        frozen = host.get(f"{API}/games/{old_game}").json()
        assert frozen["module_version_id"] == installed["module_version_id"]
        assert frozen["images"][old_patient] == old_view
