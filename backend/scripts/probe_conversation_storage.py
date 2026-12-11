"""Measure conversation storage and publishing writes without making any model calls.

From backend/: uv run --locked python -m scripts.probe_conversation_storage --out /tmp/conversation.json
Run the same script on both revisions. It simulates 15 GM beats (36 requests with a 21,482-character frozen
prefix) and 15 AI seat turns, saving through FiresideConversationStore and loading again between turns. The
content and timestamps are deterministic. SQL-bound bytes count every value passed to conversation writes;
WAL bytes count actual SQLite frames for each isolated conversation publication, after a truncating checkpoint.
Stored bytes include every cell in the session's metadata, message and instruction rows, excluding indexes.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import tempfile
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from pydantic_ai.messages import (
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from sqlalchemy import event

from fireside.agents.host import AgentHost
from fireside.llm.config import LlmConfig
from fireside.llm.gateway import build_gateway
from fireside.llm.secrets import InMemorySecretsStore
from fireside.models.agents import ConversationWindow
from fireside.models.play import SeatTurnCursor
from fireside.agents.service.conversations import FiresideConversationStore
from fireside.play.service.games import GameService
from fireside.store.orm.transaction import transaction_scope
from tests.support.env import make_env, seed

AT = datetime(2026, 12, 10, tzinfo=UTC)


def text_of_size(text, size):
    return (text * (size // len(text) + 1))[:size]


def bound_bytes(value):
    if isinstance(value, (tuple, list)):
        return sum(map(bound_bytes, value))
    if isinstance(value, dict):
        return sum(map(bound_bytes, value.values()))
    if value is None:
        return 0
    if isinstance(value, bytes):
        return len(value)
    return len(str(value).encode())


def stored_bytes(conn, seat_id):
    tables = [
        row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'seat_agent_%'")
    ]
    # Table names come only from this probe's local database schema.
    return sum(
        bound_bytes(row)
        for table in tables
        for row in conn.execute(f'SELECT * FROM "{table}" WHERE seat_id = ?', (seat_id,))
    )


async def probe(turns):
    with tempfile.TemporaryDirectory(prefix="fireside-conversation-probe-") as directory:
        env = await make_env(Path(directory))
        gateway = build_gateway(
            LlmConfig(model="test"),
            repos=env.repos,
            transaction=transaction_scope,
            clock=env.clock,
            secrets=InMemorySecretsStore(),
        )
        env.container.bind_instance(AgentHost, AgentHost(gateway))
        writes = []

        def record(conn, cursor, statement, parameters, context, executemany):
            if statement.startswith(("INSERT INTO seat_agent_", "UPDATE seat_agent_", "DELETE FROM seat_agent_")):
                writes.append(bound_bytes(parameters))

        try:
            seeded = await seed(env)
            games = await env.load(GameService)
            store = await env.load(FiresideConversationStore)
            async with env.write():
                game = await games.open(seeded.version_id)
            async with env.read() as repos:
                seats = {seat.name: seat for seat in await repos.seats.for_game(game.id)}
            event.listen(env.db.engine.sync_engine, "before_cursor_execute", record)
            result = {"turns": turns, "model_calls": 0, "roles": {}}
            with closing(sqlite3.connect(env.db.path)) as conn:
                for name, instruction_chars, content_chars in (("GM", 21_482, 8_000), ("Mara", 3_000, 1_000)):
                    instructions = text_of_size(f"Frozen {name} instructions.\n", instruction_chars)
                    previous = None
                    rows = []
                    for turn in range(1, turns + 1):
                        messages = ModelMessagesTypeAdapter.validate_json(previous.messages_json) if previous else []
                        exchanges = (3 if turn <= 6 else 2) if name == "GM" else 1
                        for step in range(exchanges):
                            content = text_of_size(
                                f"Scene evidence for {name}, turn {turn:02}, step {step}.\n", content_chars
                            )
                            call_id = f"call_{turn}_{step}"
                            parts = (
                                [UserPromptPart(content, timestamp=AT)]
                                if step == 0
                                else [
                                    ToolReturnPart(
                                        "read_doc", content, tool_call_id=f"call_{turn}_{step - 1}", timestamp=AT
                                    )
                                ]
                            )
                            messages.append(ModelRequest(parts=parts, instructions=instructions, timestamp=AT))
                            answer = (
                                [ToolCallPart("read_doc", {"ref": f"Clue {turn}-{step}"}, tool_call_id=call_id)]
                                if step < exchanges - 1
                                else [TextPart(f"<narration>The lantern reveals clue {turn}.</narration>")]
                            )
                            messages.append(ModelResponse(answer, model_name="test", timestamp=AT))
                        proposed = ConversationWindow(
                            model_id="test:default",
                            messages_json=ModelMessagesTypeAdapter.dump_json(messages).decode(),
                        )
                        assert conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
                        writes.clear()
                        cursor = SeatTurnCursor(
                            seat_id=seats[name].id, last_synced_seq=turn * 3, input_seq=turn * 3 - 1, brief_seq=1
                        )
                        async with env.write() as repos:
                            await repos.seat_turn_cursors.put(cursor)
                            await store.save(seats[name].id, proposed, previous=previous)
                        wal = Path(str(env.db.path) + "-wal")
                        rows.append(
                            {
                                "turn": turn,
                                "requests": sum(isinstance(m, ModelRequest) for m in messages),
                                "logical_json_bytes": len(proposed.messages_json.encode()),
                                "stored_bytes": stored_bytes(conn, seats[name].id),
                                "write_bind_bytes": sum(writes),
                                "wal_bytes": wal.stat().st_size if wal.exists() else 0,
                            }
                        )
                        async with env.read() as repos:
                            assert await repos.seat_turn_cursors.get(seats[name].id) == cursor
                            previous = await store.load(seats[name].id)
                        assert (
                            ModelMessagesTypeAdapter.dump_json(
                                ModelMessagesTypeAdapter.validate_json(previous.messages_json)
                            )
                            == proposed.messages_json.encode()
                        )
                    result["roles"][name] = {
                        "instructions_chars": instruction_chars,
                        "final": rows[-1],
                        "total_write_bind_bytes": sum(row["write_bind_bytes"] for row in rows),
                        "total_wal_bytes": sum(row["wal_bytes"] for row in rows),
                        "per_turn": rows,
                    }
            return result
        finally:
            await gateway.aclose()
            await env.db.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--turns", type=int, default=15)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.turns < 1:
        parser.error("--turns must be positive")
    result = asyncio.run(probe(args.turns))
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print(
        json.dumps(
            {name: {k: v for k, v in role.items() if k != "per_turn"} for name, role in result["roles"].items()},
            indent=2,
        )
    )
