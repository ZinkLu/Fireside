"""Store the active conversation as messages with shared instructions, rather than one rewritten JSON row.

Existing histories retain every message and every distinct instruction string. Session model and watermarks are
untouched. Reads still return the original loop's JSON list; only the repository knows the normalized format.
"""

from __future__ import annotations

from alembic import op
from sqlalchemy import text

from fireside_store.session_messages import encode_messages

revision = "0018_session_messages"
down_revision = "0017_session_input_seq"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE seat_agent_instructions (
            seat_id TEXT NOT NULL REFERENCES seat_agent_sessions(seat_id) ON DELETE CASCADE,
            key TEXT NOT NULL,
            content TEXT NOT NULL,
            PRIMARY KEY (seat_id, key)
        )
    """)
    op.execute("""
        CREATE TABLE seat_agent_messages (
            seat_id TEXT NOT NULL REFERENCES seat_agent_sessions(seat_id) ON DELETE CASCADE,
            position INTEGER NOT NULL CHECK (position >= 0),
            message_json TEXT NOT NULL CHECK (json_valid(message_json)),
            instructions_key TEXT,
            PRIMARY KEY (seat_id, position),
            FOREIGN KEY (seat_id, instructions_key) REFERENCES seat_agent_instructions(seat_id, key)
        )
    """)
    conn = op.get_bind()
    for seat_id, messages_json in conn.execute(text("SELECT seat_id, messages_json FROM seat_agent_sessions")):
        messages, instructions = encode_messages(messages_json)
        if instructions:
            conn.execute(
                text("INSERT INTO seat_agent_instructions (seat_id, key, content) VALUES (:seat_id, :key, :content)"),
                [{"seat_id": seat_id, "key": key, "content": content} for key, content in instructions.items()],
            )
        if messages:
            conn.execute(
                text("""INSERT INTO seat_agent_messages (seat_id, position, message_json, instructions_key)
                        VALUES (:seat_id, :position, :message_json, :instructions_key)"""),
                [
                    {
                        "seat_id": seat_id,
                        "position": position,
                        "message_json": message.message_json,
                        "instructions_key": message.instructions_key,
                    }
                    for position, message in enumerate(messages)
                ],
            )
    op.execute("ALTER TABLE seat_agent_sessions DROP COLUMN messages_json")


def downgrade() -> None:
    raise NotImplementedError("Restore a backup to revert conversation storage.")
