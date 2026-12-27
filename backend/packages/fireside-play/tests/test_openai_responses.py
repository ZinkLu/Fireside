"""An OpenAI-only table runs the Director, GM, a voice fork and a seat through Responses, whatever its reasoning."""

import json

import httpx
import pytest

from fireside_agents.host import AgentHost
from fireside_llm._pai import prompt_cache_key
from fireside_llm.config import LlmConfig, ModelConfig, ModelDefaults, ProviderConfig
from fireside_llm.gateway import build_gateway
from fireside_llm.secrets import InMemorySecretsStore
from fireside_models.llm import CallContext, Purpose
from fireside_play.service.director import DirectorService
from fireside_store.orm.transaction import transaction_scope
from tests.support.openai_responses import REASONING_EFFORT, THINKING, THINKING_IDS, function_call, responses_reply


#: The GM's working note before its narration, which no player may read.
NOTE = "The ferryman speaks first, then Mara."


@pytest.mark.parametrize("model", [None, "openai:gpt-6-astra", "openai:gpt-6-luna"], ids=["default", "astra", "luna"])
@pytest.mark.parametrize("thinking", THINKING, ids=THINKING_IDS)
async def test_reasoning_table_uses_native_tools_through_responses(bench, monkeypatch, model, thinking):
    bodies = []
    replies = iter(
        [
            function_call("read_doc", {"ref": "Mara"}),
            "Open at the harbor.",
            function_call(
                "handoff", {"kind": "speak", "speakers": ["the ferryman", "Mara"], "rolls": None, "outcome": None}
            ),
            f"{NOTE}\n<narration>The ferry docks.</narration>",
            "<speech>All aboard.</speech>",
            "<action>Mara steadies herself on the rail.</action>",
        ]
    )

    def respond(request):
        assert str(request.url) == "https://api.openai.com/v1/responses"
        body = json.loads(request.content)
        bodies.append(body)
        return responses_reply(body, next(replies))

    model_id = model or "openai:gpt-6.1-sol"
    gateway = build_gateway(
        LlmConfig(
            model=model,
            prompt_cache=True,
            thinking=thinking,
            providers={"openai": ProviderConfig(kind="openai")},
            models={model_id: ModelConfig(provider="openai", model=model_id.partition(":")[2])},
            slots=ModelDefaults(default=model_id),
        ),
        repos=bench.env.repos,
        transaction=transaction_scope,
        clock=bench.env.clock,
        secrets=InMemorySecretsStore({"openai": "test-key"}),
        transport=httpx.MockTransport(respond),
    )
    director = await bench.env.load(DirectorService)
    host = AgentHost(gateway, windows=bench.windows)
    monkeypatch.setattr(bench.turns, "agent_host", host)
    monkeypatch.setattr(director, "agent_host", host)
    game = await bench.open()
    seats = await bench.seats(game.id)
    gm = seats["GM"].id
    drafts = []
    async with bench.env.read():
        trigger = await director.due(game.id)
        assert trigger and trigger.reason == "open"
        await director.run(game.id, trigger)
        await bench.turns.run(game.id, gm, on_draft=lambda _seat, _field, text, *_: drafts.append(text))
    assert await bench.step(game.id) == "voice"
    assert await bench.step(game.id) == "seat"
    assert (await bench.games.game(game.id)).director_brief == "Open at the harbor."
    # Only the narration inside its tag reaches the live draft and the story; the working note before it never does.
    assert drafts[-1] == "The ferry docks." and not any(NOTE in text for text in drafts)
    assert not any(NOTE in e.text for e in await bench.visible(game.id, None))
    assert any(e.text == "All aboard." and e.detail.voice == "the ferryman" for e in await bench.visible(game.id, gm))
    prep, read, beat, handoff, voice, seat = bodies
    # The explicit default of this OpenAI-only workspace is gpt-6.1-sol.
    name = (model or "openai:gpt-6.1-sol").split(":")[1]
    assert all(b["model"] == name for b in bodies)
    assert all(b["store"] is False and "previous_response_id" not in b for b in bodies)
    if thinking is None:
        # Built-in play defaults: Director at low, Narrator and voice at medium, seats lightweight (none or clamped low).
        seat_effort = "none" if name == "gpt-6-luna" else "low"
        expected = ["low", "low", "medium", "medium", "medium", seat_effort]
        assert [b.get("reasoning", {}).get("effort") for b in bodies] == expected
    else:
        assert all(b.get("reasoning", {}).get("effort") == REASONING_EFFORT[name][thinking] for b in bodies)
    assert read["input"][-1]["call_id"] == "call_read_doc" and "Mara" in read["input"][-1]["output"]
    assert handoff["input"][-1]["type"] == "function_call_output" and handoff["input"][-1]["call_id"] == "call_handoff"
    for follow_up in (read, handoff):
        reasoning, call, result = follow_up["input"][-3:]
        assert reasoning["type"] == "reasoning" and reasoning["encrypted_content"] == "opaque-test-signature"
        assert call["type"] == "function_call" and call["call_id"] == result["call_id"]
    assert beat["stream"] and handoff["stream"]
    assert voice["tools"] == beat["tools"] and voice["tool_choice"] == "none"
    assert (
        voice.get("instructions") == beat.get("instructions") and voice["input"][: len(beat["input"])] == beat["input"]
    )
    ctx = CallContext(game_id=game.id, seat_id=gm)
    assert voice["prompt_cache_key"] == beat["prompt_cache_key"] == prompt_cache_key(ctx, Purpose.gm_turn)
    assert prep["prompt_cache_key"] == prompt_cache_key(ctx, Purpose.gm_prep) != beat["prompt_cache_key"]
    # The seat's reply is its turn: its one tool keeps its notebook, and nothing lets it pass instead.
    assert "write_note" in {t["name"] for t in seat["tools"]} and "pass_turn" not in {t["name"] for t in seat["tools"]}
    assert any(
        e.kind == "action" and e.text == "Mara steadies herself on the rail." for e in await bench.visible(game.id, gm)
    )
    assert (await bench.games.next_step(game.id)).kind == "gm"
