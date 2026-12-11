"""The session input watermark migration: an existing session starts it at its horizon, so no stage input repeats."""

import sqlite3

from alembic import command

from fireside_store.database import alembic_config
from tests.test_session_brief_migration import READ, UNREAD, _rows, _seat


def test_sessions_start_their_input_watermark_at_their_horizon(tmp_path):
    path = tmp_path / "fireside.db"
    command.upgrade(alembic_config(path), "0016_drop_operational_settings")
    with sqlite3.connect(path) as conn:
        conn.executescript(_rows())

    command.upgrade(alembic_config(path), "head")
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        # Until now a horizon never moved past stage input it had not delivered, so input stopped where it did.
        sessions = conn.execute(
            "SELECT seat_id, last_synced_seq, input_seq FROM seat_agent_sessions ORDER BY seat_id"
        ).fetchall()
        assert sessions == [(_seat(READ, "GM"), 3, 3), (_seat(UNREAD, "GM"), 3, 3)]
