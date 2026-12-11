"""Module archives carry and remap every asset a document's typed metadata names."""

from tests.support.media import dispose_media_envs as dispose_media_envs
from fireside_models.ids import EntityId, WorldId
from fireside_models.world import CharacterMeta, Entity
from fireside_authoring.service import packages


class PortraitMeta(CharacterMeta):
    """Metadata of a special document type that names assets, as a future type may."""

    portrait: str | None = None
    pins: dict[str, list[str]] = {}


def hero() -> Entity:
    # The character type is bound to CharacterMeta, so build the document without its type check to stand in for
    # a future special type whose metadata holds asset references.
    return Entity.model_construct(
        id=EntityId("ent_hero"),
        container_id=WorldId("wld_hero"),
        name="Mara",
        doc_type="character",
        avatar_ref="med_avatar",
        meta=PortraitMeta(seat="player", portrait="med_portrait", pins={"map": ["med_pin", "med_deep"]}),
    )


def test_export_collects_and_rewrites_every_asset_named_inside_metadata():
    doc = hero()
    refs = packages._entity_assets(doc)
    assert refs == {"med_avatar", "med_portrait", "med_pin", "med_deep"}
    packed = packages._packed(doc, {ref: f"assets/{ref}" for ref in refs})
    assert packed.avatar_ref == "assets/med_avatar"
    assert packed.meta is not None
    assert packed.meta.model_dump() == {
        "seat": "player",
        "portrait": "assets/med_portrait",
        "pins": {"map": ["assets/med_pin", "assets/med_deep"]},
    }
    assert packages._archive_paths(packed.meta.model_dump()) == {
        "assets/med_portrait",
        "assets/med_pin",
        "assets/med_deep",
    }


def test_import_maps_archive_paths_back_to_the_installed_assets():
    doc = hero()
    packed = packages._packed(doc, {ref: f"assets/{ref}" for ref in packages._entity_assets(doc)})
    installed = packages._with_assets(
        packed, {f"assets/{ref}": f"med_new_{ref[4:]}" for ref in packages._entity_assets(doc)}
    )
    assert installed.avatar_ref == "med_new_avatar"
    assert installed.meta is not None
    assert installed.meta.model_dump() == {
        "seat": "player",
        "portrait": "med_new_portrait",
        "pins": {"map": ["med_new_pin", "med_new_deep"]},
    }


def test_export_and_import_collect_and_rewrite_standalone_body_images():
    doc = Entity.model_construct(
        id=EntityId("ent_tavern"),
        container_id=WorldId("wld_tavern"),
        name="Tavern",
        doc_type="text",
        avatar_ref="med_cover",
        body_markdown=(
            "Warm hearth and inline ![ignored](asset:med_inline).\n\n"
            "![Snow night](asset:med_snow)\n\n"
            "![After brawl](asset:med_brawl)\n"
        ),
    )
    refs = packages._entity_assets(doc)
    assert refs == {"med_cover", "med_snow", "med_brawl"}

    packed = packages._packed(doc, {ref: f"assets/{ref}" for ref in refs})
    assert packed.avatar_ref == "assets/med_cover"
    assert "![Snow night](assets/med_snow)" in packed.body_markdown
    assert "![After brawl](assets/med_brawl)" in packed.body_markdown
    assert "![ignored](asset:med_inline)" in packed.body_markdown

    installed = packages._with_assets(
        packed,
        {
            "assets/med_cover": "med_new_cover",
            "assets/med_snow": "med_new_snow",
            "assets/med_brawl": "med_new_brawl",
        },
    )
    assert installed.avatar_ref == "med_new_cover"
    assert "![Snow night](asset:med_new_snow)" in installed.body_markdown
    assert "![After brawl](asset:med_new_brawl)" in installed.body_markdown
    assert "![ignored](asset:med_inline)" in installed.body_markdown

    # Raw JSON world/rule documents use asset:<old_id> -> asset:<new_id> mapping.
    world_installed = packages._with_assets(
        doc,
        {"med_cover": "med_w_cover", "med_snow": "med_w_snow", "med_brawl": "med_w_brawl"},
    )
    assert "![Snow night](asset:med_w_snow)" in world_installed.body_markdown
    assert "![After brawl](asset:med_w_brawl)" in world_installed.body_markdown


async def test_zip_round_trip_with_body_images_manifest_validation_and_single_doc_markdown(tmp_path):
    """Module ZIP export/import carries and remaps module, world, and rule body images with strict manifest validation."""
    import io
    import zipfile

    import pytest
    from fireside_kernel.errors import ValidationError

    from fireside_media.service.avatars import MediaAvatarFiles
    from tests.support.media import make_world, png_bytes
    from fireside_models.ids import RuleSnapshotId, stable_id
    from fireside_models.rule import RuleDocument, RuleSnapshot, rule_fingerprint
    from fireside_models.world import MarkdownFile, TreeNode, WorldEdition, WorldSnapshot
    from fireside_authoring.avatars import AvatarFiles
    from fireside_authoring.service.modules import ModuleService
    from fireside_authoring.service.packages import ModulePackageService
    from fireside_authoring.markdown.entry import entry_file_text
    from fireside_authoring.service.markdown_import import MarkdownImportService
    from fireside_authoring.service.worlds import WorldService

    w = await make_world(tmp_path / "src")
    w.env.container.bind_async(AvatarFiles, lambda: w.env.container.load(MediaAvatarFiles))
    modules = await w.env.load(ModuleService)
    worlds = await w.env.load(WorldService)
    pkg_svc = await w.env.load(ModulePackageService)
    md_importer = await w.env.load(MarkdownImportService)

    async with w.env.write():
        snow = (await w.assets.upload_asset(world_id=w.s.world_id, data=png_bytes((20, 40, 80)), role="scene")).asset
        brawl = (await w.assets.upload_asset(world_id=w.s.world_id, data=png_bytes((90, 30, 30)), role="scene")).asset
        world_art = (
            await w.assets.upload_asset(world_id=w.s.world_id, data=png_bytes((30, 90, 30)), role="reference")
        ).asset
        rule_art = (
            await w.assets.upload_asset(world_id=w.s.world_id, data=png_bytes((80, 80, 20)), role="reference")
        ).asset

        await w.entities.update_entity(
            w.s.entity_ids["Tavern"],
            body_markdown=f"Quiet inn.\n\n![Snow night](asset:{snow.id})\n\n![After brawl](asset:{brawl.id})\n",
        )

        # Single-doc Markdown export & workspace import preserve asset:<id> untouched.
        tavern_entity = await w.entities.get_entity(w.s.entity_ids["Tavern"])
        single_md = entry_file_text(tavern_entity)
        assert f"![Snow night](asset:{snow.id})" in single_md
        copy_world = await worlds.create_world(name="Markdown Copy")
        imported_md = await md_importer.commit(
            copy_world.id, [MarkdownFile(filename="Tavern.md", text=single_md)], {"Tavern.md": "create"}
        )
        imported_entity = await w.entities.get_entity(imported_md.created[0])
        assert f"![Snow night](asset:{snow.id})" in imported_entity.body_markdown
        assert f"![After brawl](asset:{brawl.id})" in imported_entity.body_markdown

        # Attach pinned world snapshot + rule snapshot with body images to the module before freezing.
        atlas = await worlds.create_world(name="Harbor Atlas")
        atlas_doc = await w.entities.create_entity(
            atlas.id, name="Lighthouse", body_markdown=f"Beacon.\n\n![Fog beam](asset:{world_art.id})\n"
        )
        wsnap = WorldSnapshot(
            edition=WorldEdition(
                world_id=atlas.id, name=atlas.name, file_tree=(TreeNode(id=atlas_doc.id, kind="file"),)
            ),
            documents=(
                Entity(
                    id=atlas_doc.id,
                    container_id=atlas.id,
                    name=atlas_doc.name,
                    body_markdown=atlas_doc.body_markdown,
                ),
            ),
        )
        await w.env.repos.worlds.save_snapshot(wsnap)

        rule_doc_id = EntityId("ent_rule_diag")
        rule_doc = RuleDocument(
            id=rule_doc_id,
            container_id=w.s.world_id,
            name="Cover",
            doc_type="text",
            body_markdown=f"Half cover.\n\n![Cover diagram](asset:{rule_art.id})\n",
            path="Cover",
        )
        rule_tree = (TreeNode(id=rule_doc_id, kind="file"),)
        fp = rule_fingerprint("pkgtest", "Package Rules", (), rule_tree, (rule_doc,))
        rsn = RuleSnapshot(
            id=RuleSnapshotId(stable_id("rsn", fp)),
            system="pkgtest",
            title="Package Rules",
            fingerprint=fp,
            doc_types=(),
            file_tree=rule_tree,
            documents=(rule_doc,),
        )
        await w.env.repos.rule_snapshots.archive(rsn)
        await w.env.sql(
            "INSERT INTO rules (system, world_id, title, doc_types_json, active_snapshot_id) VALUES (?, ?, ?, ?, ?)",
            ("pkgtest", w.s.world_id, "Package Rules", "[]", rsn.id),
        )

        mod_row = await w.env.repos.modules.get(w.s.module_id)
        assert mod_row is not None
        await w.env.repos.modules.save(mod_row.model_copy(update={"sources": (wsnap.binding,), "rules": "pkgtest"}))
        version = await modules.save_version(w.s.module_id, label="With all body art")

    async with w.env.read():
        _, archive_bytes = await pkg_svc.export(version.id)

    # Archive uses assets/<id> in module Markdown and bundles all 4 assets.
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as zf:
        names = set(zf.namelist())
        for aid in (snow.id, brawl.id, world_art.id, rule_art.id):
            assert f"assets/{aid}" in names
        tavern_md = zf.read("Tavern.md").decode("utf-8")
        assert f"![Snow night](assets/{snow.id})" in tavern_md
        assert f"![After brawl](assets/{brawl.id})" in tavern_md

    # Import into a fresh empty workspace and verify remapped asset IDs.
    dst = await make_world(tmp_path / "dst")
    dst.env.container.bind_async(AvatarFiles, lambda: dst.env.container.load(MediaAvatarFiles))
    dst_pkg = await dst.env.load(ModulePackageService)
    parsed = await dst_pkg.prepare_import(archive_bytes)
    async with dst.env.write():
        installed_version = await dst_pkg.install(parsed)

    installed_tavern = next(e for e in installed_version.content.entities if e.name == "Tavern")
    assert "assets/" not in installed_tavern.body_markdown
    assert snow.id not in installed_tavern.body_markdown
    assert brawl.id not in installed_tavern.body_markdown
    remapped_ids = packages._entity_assets(installed_tavern)
    assert len(remapped_ids) == 2
    async with dst.env.read():
        for new_id in remapped_ids:
            assert await dst.env.repos.media_assets.get(new_id) is not None
        dst_world_snap = await dst.env.repos.worlds.snapshot(installed_version.content.sources[0].snapshot_id)
        assert dst_world_snap is not None
        w_ids = packages._entity_assets(dst_world_snap.documents[0])
        assert len(w_ids) == 1 and world_art.id not in w_ids
        assert installed_version.content.rule_snapshot_id is not None
        dst_rule_snap = await dst.env.repos.rule_snapshots.get(installed_version.content.rule_snapshot_id)
        assert dst_rule_snap is not None
        r_ids = packages._entity_assets(dst_rule_snap.documents[0])
        assert len(r_ids) == 1 and rule_art.id not in r_ids

    # Strict manifest-vs-reference validation rejects tampering with an archive body reference.
    tampered_buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as src_zf, zipfile.ZipFile(tampered_buf, "w") as out_zf:
        for info in src_zf.infolist():
            raw = src_zf.read(info)
            if info.filename == "Tavern.md":
                raw = (raw.decode("utf-8") + "\n\n![Phantom](assets/med_missing_999)\n").encode("utf-8")
            out_zf.writestr(info, raw)
    with pytest.raises(ValidationError, match="Media files must match"):
        await dst_pkg.prepare_import(tampered_buf.getvalue())

    # Unlisted extra file under assets/ is rejected by strict manifest parity.
    extra_buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as src_zf, zipfile.ZipFile(extra_buf, "w") as out_zf:
        for info in src_zf.infolist():
            out_zf.writestr(info, src_zf.read(info))
        out_zf.writestr("assets/dangling.png", png_bytes((1, 2, 3)))
    with pytest.raises(ValidationError, match="Media files must match"):
        await dst_pkg.prepare_import(extra_buf.getvalue())

    # Raw asset:<id> left inside a module archive's Markdown body is rejected.
    raw_asset_buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as src_zf, zipfile.ZipFile(raw_asset_buf, "w") as out_zf:
        for info in src_zf.infolist():
            raw = src_zf.read(info)
            if info.filename == "Tavern.md":
                raw = (raw.decode("utf-8") + "\n\n![Dangling](asset:med_raw_123)\n").encode("utf-8")
            out_zf.writestr(info, raw)
    with pytest.raises(ValidationError, match="archive asset paths"):
        await dst_pkg.prepare_import(raw_asset_buf.getvalue())


async def test_zip_round_trip_preserves_independent_frames_on_shared_art(tmp_path):
    """Exported module packages carry each reference's role, face and stage frame into a fresh workspace."""
    from fireside_media.service.avatars import MediaAvatarFiles
    from tests.support.media import make_world, png_bytes
    from fireside_models.media import FaceFocus, StageFrame
    from fireside_authoring.avatars import AvatarFiles
    from fireside_authoring.service.modules import ModuleService
    from fireside_authoring.service.packages import ModulePackageService

    src = await make_world(tmp_path / "src")
    src.env.container.bind_async(AvatarFiles, lambda: src.env.container.load(MediaAvatarFiles))
    modules = await src.env.load(ModuleService)
    src_pkg = await src.env.load(ModulePackageService)

    pixels = png_bytes((120, 60, 40), size=(600, 800))
    frame = StageFrame(x=40, y=10, width=480, height=600)
    async with src.env.write():
        portrait = (
            await src.assets.upload_asset(
                world_id=src.s.world_id,
                data=pixels,
                filename="mara.png",
                role="portrait",
                stage_frame=frame,
                focus=FaceFocus(x=150, y=20, s=260),
            )
        ).asset
        scene = (
            await src.assets.upload_asset(
                world_id=None,
                data=pixels,
                filename="tavern.png",
                role="scene",
            )
        ).asset
        await src.entities.update_entity(src.s.entity_ids["Mara"], avatar_ref=portrait.id)
        await src.entities.update_entity(src.s.entity_ids["Tavern"], avatar_ref=scene.id)
        version = await modules.save_version(src.s.module_id, label="With focus")

    async with src.env.read():
        _, archive_bytes = await src_pkg.export(version.id)

    dst = await make_world(tmp_path / "dst")
    dst.env.container.bind_async(AvatarFiles, lambda: dst.env.container.load(MediaAvatarFiles))
    dst_pkg = await dst.env.load(ModulePackageService)
    parsed = await dst_pkg.prepare_import(archive_bytes)
    async with dst.env.write():
        imported = await dst_pkg.install(parsed)

    by_name = {entity.name: entity for entity in imported.content.entities}
    assert by_name["Mara"].avatar_ref and by_name["Tavern"].avatar_ref
    async with dst.env.read():
        dst_portrait = await dst.env.repos.media_assets.get(by_name["Mara"].avatar_ref)
        dst_scene = await dst.env.repos.media_assets.get(by_name["Tavern"].avatar_ref)
    assert dst_portrait is not None
    assert dst_portrait.role == "portrait"
    assert dst_portrait.focus == FaceFocus(x=150, y=20, s=260)
    assert dst_portrait.stage_frame == frame
    assert dst_portrait.provenance.kind == "imported"
    assert dst_scene is not None
    assert dst_scene.role == "scene"
    assert dst_scene.id != dst_portrait.id and dst_scene.blob_ref == dst_portrait.blob_ref
    assert dst_scene.stage_frame is None and dst_scene.focus is None
    assert dst_scene.provenance.kind == "imported"


async def test_zip_round_trip_with_module_cover_strict_manifest_and_legacy_archive(tmp_path):
    """Module cover_ref exports/imports strictly with metadata preserved, rejects tampering, and keeps legacy ZIPs working."""
    import io
    import zipfile

    import pytest
    from fireside_kernel.errors import ValidationError
    from fireside_kernel.front_matter import split_front_matter

    from fireside_media.service.avatars import MediaAvatarFiles
    from tests.support.media import make_world, png_bytes
    from fireside_authoring.avatars import AvatarFiles
    from fireside_authoring.service.modules import ModuleService
    from fireside_authoring.service.packages import ModulePackageService
    from fireside_authoring.markdown.entry import file_text

    src = await make_world(tmp_path / "src")
    src.env.container.bind_async(AvatarFiles, lambda: src.env.container.load(MediaAvatarFiles))
    modules = await src.env.load(ModuleService)
    src_pkg = await src.env.load(ModulePackageService)

    async with src.env.write():
        cover = (
            await src.assets.upload_asset(
                world_id=src.s.world_id,
                data=png_bytes((15, 75, 110), size=(960, 540)),
                filename="harbor-cover.png",
                role="cover",
                license_note="CC BY 4.0",
            )
        ).asset
        ws = await modules.get(src.s.module_id)
        await modules.update(src.s.module_id, expected_revision=ws.module.revision, cover_ref=cover.id)
        version = await modules.save_version(src.s.module_id, label="With cover")

    async with src.env.read():
        _, archive_bytes = await src_pkg.export(version.id)

    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as zf:
        names = set(zf.namelist())
        assert f"assets/{cover.id}" in names
        front, _ = split_front_matter("module.md", zf.read("module.md").decode("utf-8"))
        assert front["cover_ref"] == f"assets/{cover.id}"
        assert front["assets"][f"assets/{cover.id}"]["role"] == "cover"
        assert front["assets"][f"assets/{cover.id}"]["license_note"] == "CC BY 4.0"

    dst = await make_world(tmp_path / "dst")
    dst.env.container.bind_async(AvatarFiles, lambda: dst.env.container.load(MediaAvatarFiles))
    dst_pkg = await dst.env.load(ModulePackageService)
    dst_modules = await dst.env.load(ModuleService)
    parsed = await dst_pkg.prepare_import(archive_bytes)
    async with dst.env.write():
        imported = await dst_pkg.install(parsed)

    assert imported.content.cover_ref is not None and imported.content.cover_ref != cover.id
    async with dst.env.read():
        imported_ws = await dst_modules.get(imported.module_id)
        imported_asset = await dst.env.repos.media_assets.get(imported.content.cover_ref)
        refs = await dst.assets.references(imported.content.cover_ref)
    assert imported_ws.module.cover_ref == imported.content.cover_ref
    assert imported_asset is not None
    assert imported_asset.blob_ref == cover.blob_ref
    assert imported_asset.role == "cover"
    assert imported_asset.license_note == "CC BY 4.0"
    assert imported_asset.provenance.kind == "imported"
    assert refs.module_cover_ids == (imported.module_id,)
    assert refs.module_version_ids == (imported.id,)

    # 1. Dangling cover_ref pointing to a missing archive asset fails strict validation.
    dangling_buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as z_in, zipfile.ZipFile(dangling_buf, "w") as z_out:
        for info in z_in.infolist():
            raw = z_in.read(info)
            if info.filename == "module.md":
                mf, body = split_front_matter("module.md", raw.decode("utf-8"))
                mf["cover_ref"] = "assets/missing-cover.png"
                raw = file_text(mf, body).encode("utf-8")
            z_out.writestr(info, raw)
    with pytest.raises(ValidationError, match="cover_ref must match"):
        await dst_pkg.prepare_import(dangling_buf.getvalue())

    # 2. Raw non-archive cover_ref (med_...) fails strict validation.
    raw_id_buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as z_in, zipfile.ZipFile(raw_id_buf, "w") as z_out:
        for info in z_in.infolist():
            raw = z_in.read(info)
            if info.filename == "module.md":
                mf, body = split_front_matter("module.md", raw.decode("utf-8"))
                mf["cover_ref"] = "med_raw_cover"
                raw = file_text(mf, body).encode("utf-8")
            z_out.writestr(info, raw)
    with pytest.raises(ValidationError, match="cover_ref must match"):
        await dst_pkg.prepare_import(raw_id_buf.getvalue())

    # 3. The document is sufficient when an author omits the legacy cover mirror.
    unreferenced_buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as z_in, zipfile.ZipFile(unreferenced_buf, "w") as z_out:
        for info in z_in.infolist():
            raw = z_in.read(info)
            if info.filename == "module.md":
                mf, body = split_front_matter("module.md", raw.decode("utf-8"))
                mf.pop("cover_ref", None)
                raw = file_text(mf, body).encode("utf-8")
            z_out.writestr(info, raw)
    document_cover = await dst_pkg.prepare_import(unreferenced_buf.getvalue())
    assert document_cover.content.cover_ref == f"assets/{cover.id}"

    # 4. Legacy archive without cover_ref or assets imports cleanly with cover_ref=None.
    legacy_buf = io.BytesIO()
    with zipfile.ZipFile(legacy_buf, "w") as z_out:
        z_out.writestr("Legacy/module.md", "---\ntitle: Legacy Harbor\n---\nOld bell.")
        z_out.writestr("Legacy/Mara.md", "---\ntype: character\nseat: player\n---\nWatch officer.")
    legacy_parsed = await dst_pkg.prepare_import(legacy_buf.getvalue())
    async with dst.env.write():
        legacy_version = await dst_pkg.install(legacy_parsed)
    assert legacy_version.content.cover_ref is None
    async with dst.env.read():
        assert (await dst_modules.get(legacy_version.module_id)).module.cover_ref is None
