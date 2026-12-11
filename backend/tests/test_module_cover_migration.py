"""Adding modules.cover_ref preserves existing modules and frozen versions without cover_ref."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing

import pytest
from alembic import command

from fireside_bootstrap.config import FiresideConfig, StorageConfig
from fireside_bootstrap.container import Container
from fireside_models.ids import MediaAssetId, ModuleId, ModuleVersionId, WorldId
from fireside_authoring.service.modules import ModuleService
from fireside_store.database import alembic_config
from fireside_store.orm.transaction import transaction_scope

NOW = "2026-01-01T00:00:00Z"
WORLD = WorldId("wld_01J00000000000000000000901")
MODULE = ModuleId("mod_01J00000000000000000000902")
VERSION = ModuleVersionId("mvr_01J00000000000000000000903")
COVER = MediaAssetId("med_01J00000000000000000000904")


def _seed_v8(path) -> None:
    content = json.dumps(
        {
            "title": "Harbor Night",
            "seed": "Fog rolls in.",
            "rules": "",
            "rule_snapshot_id": None,
            "source_world_id": None,
            "sources": [],
            "world_name": "Harbor Night",
            "world_description": "",
            "license_note": None,
            "entities": [
                {
                    "id": "ent_01J00000000000000000000905",
                    "container_id": WORLD,
                    "name": "Mara",
                    "doc_type": "character",
                    "aliases": [],
                    "summary": "Keeper",
                    "avatar_ref": None,
                    "attributes": {},
                    "body_markdown": "Keeps the light.",
                    "source": None,
                    "meta": {"seat": "player"},
                }
            ],
            "file_tree": [{"id": "ent_01J00000000000000000000905", "kind": "file", "name": "", "parent_id": None}],
        }
    )
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(
            "INSERT INTO worlds (id, name, created_at, updated_at, rules, kind) VALUES (?, ?, ?, ?, ?, ?)",
            (WORLD, "Harbor Night", NOW, NOW, "", "module"),
        )
        conn.execute(
            "INSERT INTO documents (id, container_id, name, doc_type, aliases_json, summary, attributes_json, "
            "body_markdown, meta_json) VALUES (?, ?, ?, ?, '[]', ?, '{}', ?, ?)",
            (
                "ent_01J00000000000000000000905",
                WORLD,
                "Mara",
                "character",
                "Keeper",
                "Keeps the light.",
                '{"seat":"player"}',
            ),
        )
        conn.execute(
            "INSERT INTO modules (id, world_id, title, seed, revision, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 1, ?, ?)",
            (MODULE, WORLD, "Harbor Night", "Fog rolls in.", NOW, NOW),
        )
        conn.execute(
            "INSERT INTO module_versions (id, module_id, number, label, fingerprint, content_json, created_at) "
            "VALUES (?, ?, 1, 'v1', 'fp1', ?, ?)",
            (VERSION, MODULE, content, NOW),
        )
        asset_data = json.dumps(
            {
                "width": 800,
                "height": 450,
                "duration_ms": None,
                "title": "Cover",
                "caption": None,
                "tags": [],
                "license_note": None,
                "focus": None,
            }
        )
        conn.execute(
            "INSERT INTO media_assets (id, world_id, kind, role, blob_ref, mime, size_bytes, prov_kind, prov_json, "
            "data_json, status, created_at, updated_at) VALUES (?, ?, 'image', 'cover', ?, 'image/png', 10, "
            "'uploaded', '{\"kind\":\"uploaded\",\"license_note\":null}', ?, 'active', ?, ?)",
            (COVER, WORLD, "a" * 64, asset_data, NOW, NOW),
        )
        conn.commit()


async def test_module_cover_migration_preserves_existing_modules_and_frozen_versions(tmp_path):
    path = tmp_path / "fireside.db"
    command.upgrade(alembic_config(path), "0008_drop_seat_avatar_ref")
    _seed_v8(path)

    with closing(sqlite3.connect(path)) as conn:
        before_cols = {row[1] for row in conn.execute("PRAGMA table_info(modules)")}
        assert "cover_ref" not in before_cols

    command.upgrade(alembic_config(path), "head")

    with closing(sqlite3.connect(path)) as conn:
        after_cols = {row[1] for row in conn.execute("PRAGMA table_info(modules)")}
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    assert "front_page_id" in after_cols
    assert integrity == "ok"

    container = Container(FiresideConfig(home=str(tmp_path), model="test", storage=StorageConfig(db_path=str(path))))
    await container.start()
    try:
        modules = await container.load(ModuleService)
        async with transaction_scope():
            ws = await modules.get(MODULE)
            page = await modules.entity_service.get_entity(ws.module.front_page_id)
            assert page.body_markdown == "Fog rolls in."
            assert ws.module.cover_ref is None
            frozen_v1 = await modules.version(VERSION)
            assert frozen_v1.content.introduction == "Fog rolls in."
            assert frozen_v1.content.front_page_id is None
            assert frozen_v1.content.cover_ref is None
            updated = await modules.update(MODULE, expected_revision=ws.module.revision, cover_ref=COVER)
            assert updated.module.cover_ref == COVER
            frozen_v2 = await modules.save_version(MODULE, label="With cover")
            assert frozen_v2.content.cover_ref == COVER
            assert (await modules.version(VERSION)).content.cover_ref is None
    finally:
        await container.shutdown()


@pytest.mark.parametrize("customized", [False, True])
def test_migrated_factory_page_upgrades_in_place_while_an_authored_draft_keeps_its_own_opening(
    tmp_path, monkeypatch, customized
):
    from tests.test_authoring import edit_body
    from tests.test_rules_restart import API, client_for

    path = tmp_path / "fireside.db"
    command.upgrade(alembic_config(path), "0008_drop_seat_avatar_ref")
    _seed_v8(path)
    command.upgrade(alembic_config(path), "0011_play_harness")
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(
            "INSERT INTO sample_installs (name,version,module_id,module_version_id,installed_at) VALUES (?,?,?,?,?)",
            ("harbor", "8", MODULE, VERSION, NOW),
        )
        conn.commit()
    sample = tmp_path / "samples" / "play" / "harbor"
    sample.mkdir(parents=True)
    (sample / "module.md").write_text(
        "---\ntitle: Harbor Night\nfront_page: Prologue.md\n---\n\nGM premise in the new edition.", encoding="utf-8"
    )
    (sample / "Prologue.md").write_text("Under the tide clock.\n\nMeet the skipper at dawn.", encoding="utf-8")
    (sample / "Mara.md").write_text(
        "---\ntype: character\nmeta: {seat: player}\n---\nThe skipper's secret.", encoding="utf-8"
    )
    (sample / "Title Page.md").write_text("Private GM dispatch.", encoding="utf-8")
    monkeypatch.setenv("FIRESIDE_PRIVATE_SAMPLES", str(tmp_path / "samples"))

    with client_for(tmp_path) as host:
        old_page = host.get(f"{API}/modules/{MODULE}").json()["module"]["front_page_id"]
        if customized:
            edit_body(host, old_page, "My handwritten invitation.")
        before = host.get(f"{API}/play/library").json()["samples"]
        assert next(s for s in before if s["name"] == "harbor")["description"] == "Under the tide clock."
        installed = host.post(f"{API}/play/samples/harbor")
        installed.raise_for_status()
        current = installed.json()
        assert (current["module_id"] != MODULE) == customized
        assert current["description"] == "Under the tide clock."
        lobby = host.get(f"{API}/module-versions/{current['module_version_id']}/lobby")
        assert "Meet the skipper at dawn." in lobby.json()["seed"]
        assert all(secret not in lobby.text for secret in ("Private GM dispatch", "skipper's secret", "GM premise"))
        old = host.get(f"{API}/modules/{MODULE}/front-page").json()
        assert old["seed"] == ("My handwritten invitation." if customized else lobby.json()["seed"])
        assert host.get(f"{API}/modules/{MODULE}").json()["module"]["front_page_id"] == old_page
        assert host.get(f"{API}/module-versions/{VERSION}/lobby").json()["seed"] == "Fog rolls in."
