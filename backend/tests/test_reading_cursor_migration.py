"""Story reading cursors migrate without changing pre-existing events or viewer visibility."""

from __future__ import annotations

import sqlite3

import pytest
from alembic import command
from fireside_kernel.errors import ValidationError

from fireside.models.ids import GameId, PrincipalId, SeatId
from fireside.play.service.games import GameService
from fireside.store.database import alembic_config
from tests.support.env import make_env

NOW = "2026-12-02T08:00:00Z"
GAME = GameId("gam_legacy_reader")
OWNER = PrincipalId("prn_legacy_reader_owner")
GUEST = PrincipalId("prn_legacy_reader_guest")
GM = SeatId("seat_legacy_reader_gm")
PLAYER = SeatId("seat_legacy_reader_player")
OTHER = SeatId("seat_legacy_reader_other")

LEGACY_ROWS = f"""
INSERT INTO principals (id, kind, created_at, display_name) VALUES
    ('{OWNER}', 'owner', '{NOW}', 'Owner'),
    ('{GUEST}', 'guest', '{NOW}', 'Reader');
INSERT INTO worlds (id, name, created_at, updated_at, rules, kind)
VALUES ('wld_legacy_reader', 'Reader', '{NOW}', '{NOW}', '', 'module');
INSERT INTO modules (id, world_id, title, seed, revision, created_at, updated_at)
VALUES ('mod_legacy_reader', 'wld_legacy_reader', 'Reader', '', 1, '{NOW}', '{NOW}');
INSERT INTO module_versions (id, module_id, number, label, fingerprint, content_json, created_at)
VALUES ('mvr_legacy_reader', 'mod_legacy_reader', 1, 'v1', 'f', '{{}}', '{NOW}');
INSERT INTO games (id, module_id, module_version_id, title, rules, status, pace, scene_json, "plan",
    pending_speakers_json, created_at, updated_at)
VALUES ('{GAME}', 'mod_legacy_reader', 'mvr_legacy_reader', 'Reader', '', 'active', 'free', '{{}}', '', '[]',
    '{NOW}', '{NOW}');
INSERT INTO seats (id, game_id, role, name, aliases_json, summary, body_markdown, note, occupant_kind, occupant_name,
    on_scene, sort_order, created_at, updated_at, occupant_principal_id)
VALUES
    ('{GM}', '{GAME}', 'gm', 'GM', '[]', '', '', '', 'human', 'Owner', 1, 0, '{NOW}', '{NOW}', '{OWNER}'),
    ('{PLAYER}', '{GAME}', 'player', 'Reader', '[]', '', '', '', 'human', 'Reader', 1, 1, '{NOW}', '{NOW}', '{GUEST}'),
    ('{OTHER}', '{GAME}', 'player', 'Other', '[]', '', '', '', 'ai', '', 1, 2, '{NOW}', '{NOW}', NULL);
INSERT INTO game_events (id, game_id, seq, kind, text, visibility_json, detail_json, created_at, author_seat_id)
VALUES
    ('gev_legacy_reader_1', '{GAME}', 1, 'narration', 'Public one',
     '{{"kind":"scene","seat_ids":["{GM}","{PLAYER}","{OTHER}"]}}', '{{}}', '{NOW}', '{GM}'),
    ('gev_legacy_reader_2', '{GAME}', 2, 'state', 'Other secret',
     '{{"kind":"seats","seat_ids":["{GM}","{OTHER}"]}}', '{{}}', '{NOW}', '{GM}'),
    ('gev_legacy_reader_3', '{GAME}', 3, 'narration', 'Public three',
     '{{"kind":"scene","seat_ids":["{GM}","{PLAYER}","{OTHER}"]}}', '{{}}', '{NOW}', '{GM}');
"""


async def test_reading_cursor_migration_preserves_pre_migration_viewer_history(tmp_path):
    path = tmp_path / "fireside.db"
    command.upgrade(alembic_config(path), "0009_module_cover_ref")
    with sqlite3.connect(path) as conn:
        conn.executescript(LEGACY_ROWS)
        assert not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'game_reading_cursors'"
        ).fetchone()

    command.upgrade(alembic_config(path), "head")
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT count(*) FROM game_reading_cursors").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM game_events").fetchone()[0] == 3
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []

    env = await make_env(tmp_path)
    try:
        games = await env.load(GameService)
        async with env.read():
            guest = await env.repos.seats.get(PLAYER)
            assert guest is not None
            guest_progress = await games.reading_progress(GAME, GUEST, guest)
            owner_progress = await games.reading_progress(GAME, OWNER, None)
            assert (guest_progress.last_read_seq, guest_progress.unread_count) == (0, 2)
            assert (owner_progress.last_read_seq, owner_progress.unread_count) == (0, 3)
            with pytest.raises(ValidationError):
                await games.commit_reading(GAME, GUEST, guest, 2)

        async with env.write():
            assert (await games.commit_reading(GAME, GUEST, guest, 1)).unread_count == 1
            assert (await games.commit_reading(GAME, OWNER, None, 2)).unread_count == 1
            assert (await games.commit_reading(GAME, GUEST, guest, 0)).last_read_seq == 1

        async with env.read():
            assert (await games.reading_progress(GAME, GUEST, guest)).last_read_seq == 1
            assert (await games.reading_progress(GAME, OWNER, None)).last_read_seq == 2
    finally:
        await env.db.dispose()
