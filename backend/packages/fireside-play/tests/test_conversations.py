"""Publishing a turn against a conversation compacted since the turn loaded it."""

from __future__ import annotations

import json

import pytest

from fireside_agents.compaction import SessionSnapshot
from fireside_models.agents import ConversationWindow


@pytest.mark.parametrize("rewrite", ["append", "overflow", "model-switch"])
async def test_save_reconciles_only_a_turn_still_extending_its_original_history(bench, rewrite):
    game = await bench.open()
    gm = (await bench.seats(game.id))["GM"]
    store = bench.windows
    previous = ConversationWindow(
        model_id="test:default",
        messages_json=json.dumps(["one", "two", "three", "four"], separators=(",", ":")),
    )
    async with bench.env.write() as repos:
        await repos.conversation_windows.put(gm.id, previous)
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
        }
    )
    async with bench.env.write():
        saved = await store.save(gm.id, proposed, previous=previous)
    async with bench.env.read():
        assert await store.load(gm.id) == saved
    expected = ["new summary", "four", "prompt", "reply"] if rewrite == "append" else result
    assert json.loads(saved.messages_json) == expected
    assert saved.model_copy(update={"messages_json": proposed.messages_json}) == proposed


async def test_a_reconciled_save_rolls_back_with_the_turn(bench):
    game = await bench.open()
    gm = (await bench.seats(game.id))["GM"]
    async with bench.env.read():
        await bench.turns.run(game.id, gm.id)
        previous = await bench.windows.load(gm.id)
    store = bench.windows
    assert await store.splice(gm.id, SessionSnapshot.of(previous.model_id, previous.messages_json), '["summary"]')
    async with bench.env.read():
        compacted = await store.load(gm.id)
    proposed = previous.model_copy(
        update={"messages_json": json.dumps([*json.loads(previous.messages_json), "new turn"])}
    )
    with pytest.raises(RuntimeError, match="Publish failed"):
        async with bench.env.write():
            await store.save(gm.id, proposed, previous=previous)
            raise RuntimeError("Publish failed")
    async with bench.env.read():
        assert await store.load(gm.id) == compacted
