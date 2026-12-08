"""A workspace saved with a module cast and seat goals opens with typed document metadata."""

import json
import sqlite3

from alembic import command
from fireside.models.ids import EntityId, GameId, ModuleId, ModuleVersionId, SeatId, WorldId
from fireside.play.service.games import GameService
from fireside.store.database import alembic_config

from tests.support.env import make_env

NOW = "2026-11-30T08:00:00Z"
MODULE_WORLD, LIBRARY_WORLD = WorldId("wld_module"), WorldId("wld_library")
MODULE, VERSION = ModuleId("mod_legacy"), ModuleVersionId("mver_legacy")
GAME, SEAT = GameId("gam_legacy"), SeatId("seat_legacy")
MARA, OREN, ODD, QUINN, TOWER, STRANGER = (
    EntityId(name) for name in ("ent_mara", "ent_oren", "ent_odd", "ent_quinn", "ent_tower", "ent_stranger")
)
#: The live cast names a role the typed metadata does not know; such a member is seated as a player.
CAST = [
    {"entity_id": MARA, "role": "player", "goal": "Light the beacon"},
    {"entity_id": OREN, "role": "npc", "goal": ""},
    {"entity_id": ODD, "role": "keeper", "goal": ""},
]
CHILD_TABLES = (
    "documents",
    "module_versions",
    "games",
    "seats",
    "sample_installs",
    "authoring_sessions",
    "authoring_proposals",
    "authoring_messages",
)


def _document(entity_id: EntityId, name: str) -> dict[str, object]:
    return {
        "id": entity_id,
        "container_id": MODULE_WORLD,
        "name": name,
        "doc_type": "character",
        "aliases": [],
        "summary": "",
        "avatar_ref": None,
        "attributes": {},
        "body_markdown": f"{name}.",
        "source": None,
    }


FROZEN_ENTITIES = [_document(MARA, "Mara"), _document(OREN, "Oren"), _document(ODD, "Odd"), _document(QUINN, "Quinn")]
FROZEN_CONTENT = {
    "title": "Belfry",
    "seed": "A buried bell.",
    "rules": "",
    "rule_snapshot_id": None,
    "source_world_id": None,
    "sources": [],
    "cast": CAST,
    "world_name": "Belfry",
    "world_description": "",
    "license_note": None,
    "entities": FROZEN_ENTITIES,
    "file_tree": [{"id": doc["id"], "kind": "file", "name": "", "parent_id": None} for doc in FROZEN_ENTITIES],
}
LEGACY_ROWS = f"""
INSERT INTO worlds (id, name, created_at, updated_at, rules, kind) VALUES
    ('{MODULE_WORLD}', 'Belfry', '{NOW}', '{NOW}', '', 'module'),
    ('{LIBRARY_WORLD}', 'Harbor', '{NOW}', '{NOW}', '', 'world');
INSERT INTO modules (id, world_id, title, seed, cast_json, revision, created_at, updated_at)
VALUES ('{MODULE}', '{MODULE_WORLD}', 'Belfry', 'A buried bell.', '{json.dumps(CAST)}', 3, '{NOW}', '{NOW}');
INSERT INTO module_versions (id, module_id, number, label, fingerprint, content_json, created_at)
VALUES ('{VERSION}', '{MODULE}', 1, 'First', 'f', '{json.dumps(FROZEN_CONTENT)}', '{NOW}');
INSERT INTO documents (id, container_id, name, doc_type, aliases_json, summary, attributes_json, body_markdown)
VALUES
    ('{MARA}', '{MODULE_WORLD}', 'Mara', 'character', '[]', '', '{{}}', 'Mara.'),
    ('{OREN}', '{MODULE_WORLD}', 'Oren', 'character', '[]', '', '{{}}', 'Oren.'),
    ('{ODD}', '{MODULE_WORLD}', 'Odd', 'character', '[]', '', '{{}}', 'Odd.'),
    ('{QUINN}', '{MODULE_WORLD}', 'Quinn', 'character', '[]', '', '{{}}', 'Quinn.'),
    ('{TOWER}', '{MODULE_WORLD}', 'Tower', 'text', '[]', '', '{{}}', 'A tower.'),
    ('{STRANGER}', '{LIBRARY_WORLD}', 'Stranger', 'character', '[]', '', '{{}}', 'A stranger.');
INSERT INTO games (id, module_id, module_version_id, title, rules, status, pace, "plan", pending_speakers_json,
    created_at, updated_at)
VALUES ('{GAME}', '{MODULE}', '{VERSION}', 'Belfry', '', 'active', 'free', '', '[]', '{NOW}', '{NOW}');
INSERT INTO seats (id, game_id, role, name, aliases_json, summary, body_markdown, note, goal, occupant_kind,
    occupant_name, sort_order, created_at, updated_at, entity_id)
VALUES ('{SEAT}', '{GAME}', 'player', 'Mara', '[]', '', '', '', 'Light the beacon', 'ai', '', 1, '{NOW}', '{NOW}',
    '{MARA}');
INSERT INTO sample_installs (name, module_id, module_version_id, version, installed_at)
VALUES ('sunken-belfry', '{MODULE}', '{VERSION}', '6', '{NOW}');
INSERT INTO authoring_sessions (id, world_id, module_id, title, created_at, updated_at)
VALUES ('aus_legacy', '{MODULE_WORLD}', '{MODULE}', 'Session', '{NOW}', '{NOW}');
INSERT INTO authoring_proposals (id, world_id, module_id, session_id, status, summary, operations_json, citations_json,
    base_revision, revision, applied_operation_indexes_json, result_ids_json, created_at)
VALUES ('aup_legacy', '{MODULE_WORLD}', '{MODULE}', 'aus_legacy', 'pending', '', '[]', '[]', 'rev', 1, '[]', '[]',
    '{NOW}');
INSERT INTO authoring_messages (id, session_id, role, content, citations_json, created_at)
VALUES ('aum_legacy', 'aus_legacy', 'user', 'Hello', '[]', '{NOW}');
"""


async def test_seats_move_from_the_module_cast_into_typed_document_metadata(tmp_path):
    path = tmp_path / "fireside.db"
    command.upgrade(alembic_config(path), "0006_shared_scene")
    with sqlite3.connect(path) as conn:
        conn.executescript(LEGACY_ROWS)
    env = await make_env(tmp_path)
    with sqlite3.connect(path) as conn:
        columns = {
            table: {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
            for table in ("documents", "modules", "seats")
        }
        front_page = conn.execute("SELECT front_page_id FROM modules WHERE id=?", (MODULE,)).fetchone()[0]
        metas = dict(conn.execute("SELECT id, meta_json FROM documents"))
        rows = {table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in CHILD_TABLES}
        ddl = dict(conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table'"))
        violations = conn.execute("PRAGMA foreign_key_check").fetchall()
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]

    assert "meta_json" in columns["documents"]
    assert "cast_json" not in columns["modules"] and "goal" not in columns["seats"]
    # Only seated characters of the module's own world are backfilled.
    assert metas == {
        MARA: '{"seat":"player"}',
        OREN: '{"seat":"npc"}',
        ODD: '{"seat":"player"}',
        QUINN: None,
        TOWER: None,
        STRANGER: None,
        front_page: None,
    }
    assert rows == dict.fromkeys(CHILD_TABLES, 1) | {"documents": 7}
    for table in ("module_versions", "sample_installs", "authoring_sessions", "authoring_proposals"):
        assert "REFERENCES modules (id)" in ddl[table], table
    assert violations == [] and integrity == "ok"

    async with env.read() as repos:
        module = await repos.modules.get(MODULE)
        version = await repos.module_versions.get(VERSION)
        directory = {entry.name: entry.seat for entry in await repos.entities.directory(MODULE_WORLD)}
        seats = await repos.seats.for_game(GAME)
    assert module is not None and (module.title, module.revision) == ("Belfry", 3)
    assert directory == {
        "Mara": "player",
        "Oren": "npc",
        "Odd": "player",
        "Quinn": None,
        "Tower": None,
        "Title Page": None,
    }
    # A version frozen before the change keeps its stored content and reads its cast as seats.
    assert version is not None
    assert [(entity.name, role) for entity, role in version.content.seated] == [
        ("Mara", "player"),
        ("Oren", "npc"),
        ("Odd", "player"),
    ]
    assert [seat.name for seat in seats] == ["Mara"]
    await env.db.dispose()


async def test_frozen_versions_keep_their_cast_order_and_untreed_seats(tmp_path):
    """A frozen cast keeps its order and every seat, even where the file tree disagrees or is empty."""
    path = tmp_path / "fireside.db"
    command.upgrade(alembic_config(path), "0006_shared_scene")
    reordered = {
        **FROZEN_CONTENT,
        "cast": [{"entity_id": ODD, "role": "player"}, {"entity_id": OREN, "role": "npc"}, {"entity_id": MARA}],
        # Mara is missing from the tree; the tree orders Oren before Odd.
        "file_tree": [{"id": doc, "kind": "file", "name": "", "parent_id": None} for doc in (QUINN, OREN, ODD)],
    }
    untreed = {**FROZEN_CONTENT, "file_tree": []}
    versions = {ModuleVersionId("mver_reordered"): reordered, ModuleVersionId("mver_untreed"): untreed}
    with sqlite3.connect(path) as conn:
        conn.executescript(LEGACY_ROWS)
        conn.executemany(
            "INSERT INTO module_versions (id, module_id, number, label, fingerprint, content_json, created_at)"
            " VALUES (?, ?, ?, 'Later', 'f', ?, ?)",
            [(vid, MODULE, n, json.dumps(content), NOW) for n, (vid, content) in enumerate(versions.items(), 2)],
        )
    env = await make_env(tmp_path)
    games = await env.load(GameService)

    async with env.read() as repos:
        frozen = {vid: await repos.module_versions.get(vid) for vid in versions}
    assert [(e.name, role) for e, role in frozen[ModuleVersionId("mver_reordered")].content.seated] == [
        ("Odd", "player"),
        ("Oren", "npc"),
        ("Mara", "player"),
    ]
    for version_id in versions:
        async with env.write():
            game = await games.open(version_id)
        async with env.read() as repos:
            seats = [seat for seat in await repos.seats.for_game(game.id) if seat.role != "gm"]
        expected = ["Odd", "Oren", "Mara"] if version_id == "mver_reordered" else ["Mara", "Oren", "Odd"]
        assert [seat.name for seat in sorted(seats, key=lambda seat: seat.sort_order)] == expected
    await env.db.dispose()
