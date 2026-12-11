"""Existing conversations migrate without losing model context or either kind of watermark."""

import json
import sqlite3

import pytest
from alembic import command
from pydantic_ai.messages import ModelMessagesTypeAdapter, ModelRequest, ModelResponse, TextPart, UserPromptPart

from fireside_store.database import alembic_config
from tests.support.env import make_env
from tests.test_session_brief_migration import READ, UNREAD, _rows, _seat


async def test_migration_restores_every_original_request_and_cascades_with_its_seat(tmp_path):
    path = tmp_path / "fireside.db"
    command.upgrade(alembic_config(path), "0017_session_input_seq")
    instructions = "Frozen instructions.\nUnicode: café 🌲.\n" * 100
    messages = [
        ModelRequest([UserPromptPart("One.")], instructions=instructions),
        ModelResponse([TextPart("One answer.")]),
        ModelRequest([UserPromptPart("Two.")], instructions=instructions),
        ModelResponse([TextPart("Two answer.")]),
        ModelRequest([UserPromptPart("Changed.")], instructions="Different instructions.  "),
        ModelRequest([UserPromptPart("Empty.")], instructions=""),
        ModelRequest([UserPromptPart("None.")], instructions=None),
    ]
    original = ModelMessagesTypeAdapter.dump_json(messages)
    with sqlite3.connect(path) as conn:
        conn.executescript(_rows())
        conn.execute(
            "UPDATE seat_agent_sessions SET messages_json = ?, input_seq = 2, brief_seq = 1 WHERE seat_id = ?",
            (original.decode(), _seat(READ, "GM")),
        )
    command.upgrade(alembic_config(path), "head")
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert "messages_json" not in {column[1] for column in conn.execute("PRAGMA table_info(seat_agent_sessions)")}
        assert conn.execute("SELECT COUNT(*) FROM seat_agent_messages").fetchone()[0] == len(messages)
        stored = {row[0] for row in conn.execute("SELECT content FROM seat_agent_instructions")}
        assert stored == {instructions, "Different instructions.  ", ""}
        assert all(instructions not in row[0] for row in conn.execute("SELECT message_json FROM seat_agent_messages"))
    env = await make_env(tmp_path)
    try:
        async with env.read() as repos:
            restored = await repos.conversation_windows.get(_seat(READ, "GM"))
            empty = await repos.conversation_windows.get(_seat(UNREAD, "GM"))
            cursor = await repos.seat_turn_cursors.get(_seat(READ, "GM"))
        assert (restored.model_id, cursor.last_synced_seq, cursor.input_seq, cursor.brief_seq) == (
            "test:default",
            3,
            2,
            1,
        )
        assert (
            ModelMessagesTypeAdapter.dump_json(ModelMessagesTypeAdapter.validate_json(restored.messages_json))
            == original
        )
        assert empty.messages_json == "[]"
        # The same repository can append immediately after migration, preserving the old requests byte for byte.
        messages.append(ModelResponse([TextPart("After restart.")]))
        appended = restored.model_copy(update={"messages_json": ModelMessagesTypeAdapter.dump_json(messages).decode()})
        async with env.write() as repos:
            await repos.conversation_windows.put(cursor.seat_id, appended)
        async with env.read() as repos:
            assert await repos.conversation_windows.get(cursor.seat_id) == appended
        async with env.write():
            await env.sql("DELETE FROM seats WHERE id = ?", (cursor.seat_id,))
        assert await env.db.integrity_check() == []
        with sqlite3.connect(path) as conn:
            assert conn.execute("SELECT COUNT(*) FROM seat_agent_messages").fetchone()[0] == 0
            assert conn.execute("SELECT COUNT(*) FROM seat_agent_instructions").fetchone()[0] == 0
    finally:
        await env.db.dispose()


def test_invalid_legacy_history_rolls_back_the_schema_and_data_together(tmp_path):
    path = tmp_path / "fireside.db"
    command.upgrade(alembic_config(path), "0017_session_input_seq")
    with sqlite3.connect(path) as conn:
        conn.executescript(_rows())
        conn.execute("UPDATE seat_agent_sessions SET messages_json = ?", (json.dumps({"not": "a message list"}),))
    with pytest.raises(ValueError, match="list of messages"):
        command.upgrade(alembic_config(path), "head")
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0017_session_input_seq"
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM seat_agent_sessions WHERE messages_json = ?",
                (json.dumps({"not": "a message list"}),),
            ).fetchone()[0]
            == 2
        )
        assert not conn.execute(
            "SELECT name FROM sqlite_master WHERE name IN ('seat_agent_messages', 'seat_agent_instructions')"
        ).fetchall()
