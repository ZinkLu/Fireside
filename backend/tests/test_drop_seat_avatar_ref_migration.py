"""Dropping seats.avatar_ref keeps games intact and projects portraits from frozen module documents."""

import hashlib
import json
import sqlite3

from alembic import command
from fireside_models.ids import EntityId, GameId, MediaAssetId, ModuleId, ModuleVersionId, SeatId, WorldId
from fireside_play.service.games import GameService
from fireside_store.database import alembic_config

from tests.support.env import make_env

NOW = "2026-12-01T08:00:00Z"
WORLD = WorldId("wld_legacy_av")
MODULE = ModuleId("mod_legacy_av")
VERSION = ModuleVersionId("mver_legacy_av")
GAME = GameId("gam_legacy_av")
GM_SEAT = SeatId("seat_legacy_gm")
MARA_SEAT = SeatId("seat_legacy_mara")
MARA_DOC = EntityId("ent_legacy_mara")
PORTRAIT = MediaAssetId("med_legacy_portrait")
DIGEST = hashlib.sha256(b"legacy-portrait").hexdigest()

FROZEN_CONTENT = {
    "title": "Belfry",
    "seed": "A buried bell.",
    "rules": "",
    "rule_snapshot_id": None,
    "source_world_id": None,
    "sources": [],
    "world_name": "Belfry",
    "world_description": "",
    "license_note": None,
    "entities": [
        {
            "id": MARA_DOC,
            "container_id": WORLD,
            "name": "Mara",
            "doc_type": "character",
            "aliases": [],
            "summary": "Harbor watch",
            "avatar_ref": PORTRAIT,
            "attributes": {},
            "body_markdown": "Mara.",
            "source": None,
            "meta": {"seat": "player"},
        }
    ],
    "file_tree": [{"id": MARA_DOC, "kind": "file", "name": "", "parent_id": None}],
}

ASSET_DATA = {
    "width": 900,
    "height": 1200,
    "duration_ms": None,
    "title": "Mara",
    "caption": None,
    "tags": [],
    "license_note": None,
    "focus": None,
}

LEGACY_ROWS = f"""
INSERT INTO worlds (id, name, created_at, updated_at, rules, kind)
VALUES ('{WORLD}', 'Belfry', '{NOW}', '{NOW}', '', 'module');
INSERT INTO media_assets (id, world_id, kind, role, blob_ref, mime, size_bytes, data_json, prov_kind, prov_json, status,
    created_at, updated_at)
VALUES ('{PORTRAIT}', '{WORLD}', 'image', 'portrait', '{DIGEST}', 'image/png', 128,
    '{json.dumps(ASSET_DATA)}', 'uploaded', '{{"kind":"uploaded","license_note":null}}', 'active', '{NOW}', '{NOW}');
INSERT INTO modules (id, world_id, title, seed, revision, created_at, updated_at)
VALUES ('{MODULE}', '{WORLD}', 'Belfry', 'A buried bell.', 1, '{NOW}', '{NOW}');
INSERT INTO module_versions (id, module_id, number, label, fingerprint, content_json, created_at)
VALUES ('{VERSION}', '{MODULE}', 1, 'v1', 'f', '{json.dumps(FROZEN_CONTENT)}', '{NOW}');
INSERT INTO games (id, module_id, module_version_id, title, rules, status, pace, scene_json, "plan",
    pending_speakers_json, created_at, updated_at)
VALUES ('{GAME}', '{MODULE}', '{VERSION}', 'Belfry', '', 'active', 'free', '{{"title":"Docks","time":""}}', '', '[]',
    '{NOW}', '{NOW}');
INSERT INTO seats (id, game_id, role, name, aliases_json, summary, body_markdown, note, occupant_kind, occupant_name,
    on_scene, sort_order, created_at, updated_at, entity_id, avatar_ref)
VALUES
    ('{GM_SEAT}', '{GAME}', 'gm', 'GM', '[]', '', '', '', 'human', 'Host', 1, 0, '{NOW}', '{NOW}', NULL, NULL),
    ('{MARA_SEAT}', '{GAME}', 'player', 'Mara', '[]', 'Harbor watch', 'Mara.', '', 'ai', '', 1, 1, '{NOW}', '{NOW}',
     '{MARA_DOC}', '{PORTRAIT}');
"""


async def test_drop_seat_avatar_ref_migration_preserves_seats_and_projects_from_frozen_docs(tmp_path):
    path = tmp_path / "fireside.db"
    command.upgrade(alembic_config(path), "0007_typed_document_meta")
    with sqlite3.connect(path) as conn:
        before_cols = {row[1] for row in conn.execute("PRAGMA table_info(seats)")}
        assert "avatar_ref" in before_cols
        conn.executescript(LEGACY_ROWS)

    env = await make_env(tmp_path)
    with sqlite3.connect(path) as conn:
        after_cols = {row[1] for row in conn.execute("PRAGMA table_info(seats)")}
        violations = conn.execute("PRAGMA foreign_key_check").fetchall()
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    assert "avatar_ref" not in after_cols
    assert violations == [] and integrity == "ok"

    games = await env.load(GameService)
    async with env.read():
        view = await games.view(GAME, None)
    mara = next(seat for seat in view.seats if seat.id == MARA_SEAT)
    assert mara.entity_id == MARA_DOC
    assert MARA_DOC in view.images
    assert view.images[MARA_DOC].key == DIGEST
    assert (view.images[MARA_DOC].width, view.images[MARA_DOC].height) == (900, 1200)
    await env.db.dispose()
