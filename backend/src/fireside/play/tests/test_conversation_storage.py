"""Conversation persistence must not rewrite the old requests or their frozen instructions."""

import json
import sqlite3
from contextlib import closing

import pytest
from pydantic_ai.messages import ModelMessagesTypeAdapter, UserPromptPart
from sqlalchemy import event

from fireside.agents.compaction import SessionSnapshot
from fireside.llm._pai import _TestModelFunction, get_current_metering
from fireside.models.llm import Purpose
from fireside.models.agents import ConversationWindow


async def test_publishing_an_append_writes_only_the_new_messages(bench):
    game = await bench.open()
    gm = (await bench.seats(game.id))["GM"]
    store = bench.windows
    instructions = "Frozen instructions.\n" * 1_000
    history = [
        {"kind": "request", "instructions": instructions, "parts": [{"content": f"Old prompt {i}"}]} for i in range(30)
    ]
    previous = ConversationWindow(
        model_id="test:default",
        messages_json=json.dumps(history, separators=(",", ":")),
    )
    async with bench.env.write():
        await store.save(gm.id, previous, previous=None)
    writes = []

    def record(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith(("INSERT", "UPDATE", "DELETE")):
            writes.append((statement, parameters))

    event.listen(bench.env.db.engine.sync_engine, "before_cursor_execute", record)
    try:
        proposed = previous.model_copy(
            update={
                "messages_json": json.dumps(
                    [*history, {"kind": "request", "instructions": instructions, "parts": [{"content": "New prompt"}]}],
                    separators=(",", ":"),
                ),
            }
        )
        async with bench.env.write():
            await store.save(gm.id, proposed, previous=previous)
        async with bench.env.read():
            restored = await store.load(gm.id)
        assert json.loads(restored.messages_json) == json.loads(proposed.messages_json)
        bound = json.dumps([parameters for _, parameters in writes])
        assert "Old prompt" not in bound
        assert "Frozen instructions" not in bound
        assert "New prompt" in bound
        assert len(bound.encode()) < 2_000
        assert not any(statement.startswith("DELETE") for statement, _ in writes)
    finally:
        event.remove(bench.env.db.engine.sync_engine, "before_cursor_execute", record)


@pytest.mark.parametrize("name,purpose", [("GM", Purpose.gm_turn), ("Mara", Purpose.seat_turn)])
async def test_a_restarted_turn_sends_the_original_model_visible_history(bench, monkeypatch, name, purpose):
    game = await bench.open()
    seats = await bench.seats(game.id)
    async with bench.env.read():
        await bench.turns.run(game.id, seats["GM"].id)
        if name != "GM":
            await bench.turns.run(game.id, seats[name].id)
        saved = await bench.windows.load(seats[name].id)
    if name != "GM":
        async with bench.env.write():
            await bench.table.call_on(game.id, [seats[name].id])
    # Dispose all database connections. Resume from persistent storage, with a fresh loop agent.
    await bench.env.db.dispose()
    bench.env.db.bind(bus=bench.env.bus, clock=bench.env.clock)
    sent = []
    answer = _TestModelFunction.__call__

    def record(self, messages, info, *, apply_latency=True):
        if get_current_metering().purpose == purpose and any(isinstance(p, UserPromptPart) for p in messages[-1].parts):
            sent.append(ModelMessagesTypeAdapter.dump_json(messages[:-1]))
        return answer(self, messages, info, apply_latency=apply_latency)

    monkeypatch.setattr(_TestModelFunction, "__call__", record)
    async with bench.env.read():
        restored = await bench.windows.load(seats[name].id)
        assert (
            ModelMessagesTypeAdapter.dump_json(ModelMessagesTypeAdapter.validate_json(restored.messages_json))
            == saved.messages_json.encode()
        )
        await bench.turns.run(game.id, seats[name].id)
    assert sent == [saved.messages_json.encode()]


async def test_compaction_reconciliation_and_rewrites_retain_only_the_active_instructions(bench):
    game = await bench.open()
    gm = (await bench.seats(game.id))["GM"]
    store = bench.windows

    def request(text, instructions):
        return {"kind": "request", "parts": [{"content": text}], "instructions": instructions}

    def history(*messages):
        return json.dumps(messages, separators=(",", ":"))

    def stored():
        with closing(sqlite3.connect(bench.env.db.path)) as conn:
            return (
                conn.execute("SELECT COUNT(*) FROM seat_agent_messages WHERE seat_id = ?", (gm.id,)).fetchone()[0],
                {
                    row[0]
                    for row in conn.execute("SELECT content FROM seat_agent_instructions WHERE seat_id = ?", (gm.id,))
                },
            )

    old = [request(str(i), "Original instructions") for i in range(4)]
    previous = ConversationWindow(model_id="test:default", messages_json=history(*old))
    async with bench.env.write():
        await store.save(gm.id, previous, previous=None)
    assert stored() == (4, {"Original instructions"})
    snapshot = SessionSnapshot.of(previous.model_id, history(*old[:2]))
    summary = request("Summary", "Summary instructions")
    assert await store.splice(gm.id, snapshot, history(summary))
    assert stored() == (3, {"Original instructions", "Summary instructions"})
    proposed = previous.model_copy(
        update={"messages_json": history(*old, request("New turn", "Original instructions"))}
    )
    async with bench.env.write():
        reconciled = await store.save(gm.id, proposed, previous=previous)
    assert json.loads(reconciled.messages_json) == [summary, *old[2:], request("New turn", "Original instructions")]
    assert stored() == (4, {"Original instructions", "Summary instructions"})
    assert not await store.splice(gm.id, snapshot, history(request("Stale summary", "Stale instructions")))
    assert stored() == (4, {"Original instructions", "Summary instructions"})
    # A model switch or in-turn summary replaces the window; discarded instructions must not form an archive.
    rewritten = reconciled.model_copy(
        update={"model_id": "test:other", "messages_json": history(request("Portable", "New instructions"))}
    )
    with pytest.raises(RuntimeError, match="Publish failed"):
        async with bench.env.write():
            await store.save(gm.id, rewritten, previous=reconciled)
            raise RuntimeError("Publish failed")
    assert stored() == (4, {"Original instructions", "Summary instructions"})
    async with bench.env.write():
        await store.save(gm.id, rewritten, previous=reconciled)
    assert stored() == (1, {"New instructions"})
    async with bench.env.read():
        assert await store.load(gm.id) == rewritten
    async with bench.env.write():
        await bench.env.sql("DELETE FROM games WHERE id = ?", (game.id,))
    assert stored() == (0, set())
    assert not await store.splice(gm.id, SessionSnapshot.of(rewritten.model_id, rewritten.messages_json), "[]")


async def test_a_seat_cursor_can_advance_independently_of_a_native_window(bench):
    from fireside.models.play import SeatTurnCursor

    game = await bench.open()
    gm = (await bench.seats(game.id))["GM"]
    cursor = SeatTurnCursor(seat_id=gm.id, last_synced_seq=3, input_seq=2, brief_seq=1)
    window = ConversationWindow(model_id="test:default", messages_json="[]")
    async with bench.env.write() as repos:
        await repos.seat_turn_cursors.put(cursor)
        assert await repos.conversation_windows.get(gm.id) is None
        await repos.conversation_windows.put(gm.id, window)
        assert await repos.seat_turn_cursors.get(gm.id) == cursor
        await repos.seat_turn_cursors.put(cursor.model_copy(update={"last_synced_seq": 4}))
        assert await repos.conversation_windows.get(gm.id) == window
