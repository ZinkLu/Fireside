"""Adding modules.cover_ref preserves existing modules and frozen versions without cover_ref."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing

from alembic import command

from fireside.bootstrap.config import FiresideConfig, StorageConfig
from fireside.bootstrap.container import Container
from fireside.models.ids import MediaAssetId, ModuleId, ModuleVersionId, WorldId
from fireside.module.service.modules import ModuleService
from fireside.store.database import alembic_config
from fireside.store.orm.transaction import transaction_scope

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
    assert "cover_ref" in after_cols
    assert integrity == "ok"

    container = Container(FiresideConfig(home=str(tmp_path), storage=StorageConfig(db_path=str(path))))
    await container.start()
    try:
        modules = await container.load(ModuleService)
        async with transaction_scope():
            ws = await modules.get(MODULE)
            assert ws.module.cover_ref is None
            frozen_v1 = await modules.version(VERSION)
            assert frozen_v1.content.cover_ref is None
            updated = await modules.update(MODULE, expected_revision=ws.module.revision, cover_ref=COVER)
            assert updated.module.cover_ref == COVER
            frozen_v2 = await modules.save_version(MODULE, label="With cover")
            assert frozen_v2.content.cover_ref == COVER
            assert (await modules.version(VERSION)).content.cover_ref is None
    finally:
        await container.shutdown()
