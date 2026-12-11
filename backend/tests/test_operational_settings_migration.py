"""Migration #194 drops operational settings without touching historical game state."""

import sqlite3

from alembic import command

from fireside_store.database import alembic_config
from tests.support.env import make_env
from tests.test_session_brief_migration import NOW, READ, VERSION, _rows, _seat


async def test_drop_settings_preserves_game_seat_model_history_and_sample_installs(tmp_path):
    path = tmp_path / "fireside.db"
    command.upgrade(alembic_config(path), "0015_snapshot_document_index")
    with sqlite3.connect(path) as conn:
        conn.executescript(_rows())
        conn.execute("UPDATE seats SET model_id = 'openai:historical-seat' WHERE id = ?", (_seat(READ, "Mara"),))
        conn.execute(
            "UPDATE seat_agent_sessions SET model_id = 'anthropic:historical-gm' WHERE seat_id = ?",
            (_seat(READ, "GM"),),
        )
        conn.executemany(
            "INSERT INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)",
            [
                ("model_defaults", '{"default":"openai:old"}', NOW),
                ("agent_template:gm", '{"role":"gm","model":"openai:old"}', NOW),
                ("preferences", '{"display_name":"Old"}', NOW),
            ],
        )
        conn.execute(
            "INSERT INTO sample_installs (name, module_id, module_version_id, version, installed_at) "
            "VALUES ('belfry', 'mod_brief', ?, '1', ?)",
            (VERSION, NOW),
        )

    command.upgrade(alembic_config(path), "head")
    with sqlite3.connect(path) as conn:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "settings" not in tables and "sample_installs" in tables
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("SELECT model_id FROM seats WHERE id = ?", (_seat(READ, "Mara"),)).fetchone()[0] == (
            "openai:historical-seat"
        )
        assert (
            conn.execute("SELECT model_id FROM seat_agent_sessions WHERE seat_id = ?", (_seat(READ, "GM"),)).fetchone()[
                0
            ]
            == "anthropic:historical-gm"
        )

    env = await make_env(tmp_path)
    try:
        async with env.read() as repos:
            game = await repos.games.get(READ)
            seat = await repos.seats.get(_seat(READ, "Mara"))
            session = await repos.conversation_windows.get(_seat(READ, "GM"))
            sample = await repos.sample_installs.find("belfry")
            assert game is not None and game.id == READ
            assert seat is not None and seat.model_id == "openai:historical-seat"
            assert session is not None and session.model_id == "anthropic:historical-gm"
            assert sample is not None and sample.module_version_id == VERSION
    finally:
        await env.db.dispose()
