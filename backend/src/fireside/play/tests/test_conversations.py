"""Publishing a turn against a conversation compacted since the turn loaded it."""

from __future__ import annotations

import json

import pytest

from fireside.agents.compaction import SessionSnapshot
from fireside.models.play import SeatAgentSession


@pytest.mark.parametrize("rewrite", ["append", "overflow", "model-switch"])
async def test_save_reconciles_only_a_turn_still_extending_its_original_history(bench, rewrite):
    game = await bench.open()
    gm = (await bench.seats(game.id))["GM"]
    store = bench.turns.conversations
    previous = SeatAgentSession(
        seat_id=gm.id,
        model_id="test:default",
        messages_json=json.dumps(["one", "two", "three", "four"], separators=(",", ":")),
        last_synced_seq=4,
        input_seq=3,
        brief_seq=2,
    )
    async with bench.env.write() as repos:
        await repos.seat_agent_sessions.put(previous)
    # Compact a snapshot older than the turn's input, then compact again before the turn publishes.
    assert await store.splice(gm.id, SessionSnapshot.of(previous.model_id, json.dumps(["one", "two"])), '["summary"]')
    assert await store.splice(gm.id, SessionSnapshot.of(previous.model_id, '["summary", "three"]'), '["new summary"]')
    result = {
        "append": ["one", "two", "three", "four", "prompt", "reply"],
        "overflow": ["in-turn summary", "prompt", "reply"],
        "model-switch": ["portable history", "prompt", "reply"],
    }[rewrite]
    proposed = previous.model_copy(
        update={
            "messages_json": json.dumps(result, separators=(",", ":")),
            "model_id": "test:other" if rewrite == "model-switch" else previous.model_id,
            "last_synced_seq": 8,
            "input_seq": 6,
            "brief_seq": 5,
        }
    )
    async with bench.env.write():
        saved = await store.save(proposed, previous=previous)
    async with bench.env.read():
        assert await store.load(gm.id) == saved
    expected = ["new summary", "four", "prompt", "reply"] if rewrite == "append" else result
    assert json.loads(saved.messages_json) == expected
    assert saved.model_copy(update={"messages_json": proposed.messages_json}) == proposed


async def test_a_reconciled_save_rolls_back_with_the_turn(bench):
    game = await bench.open()
    gm = (await bench.seats(game.id))["GM"]
    async with bench.env.read():
        previous = await bench.turns.run(game.id, gm.id)
    store = bench.turns.conversations
    assert await store.splice(gm.id, SessionSnapshot.of(previous.model_id, previous.messages_json), '["summary"]')
    async with bench.env.read():
        compacted = await store.load(gm.id)
    proposed = previous.model_copy(
        update={"messages_json": json.dumps([*json.loads(previous.messages_json), "new turn"])}
    )
    with pytest.raises(RuntimeError, match="Publish failed"):
        async with bench.env.write():
            await store.save(proposed, previous=previous)
            raise RuntimeError("Publish failed")
    async with bench.env.read():
        assert await store.load(gm.id) == compacted
