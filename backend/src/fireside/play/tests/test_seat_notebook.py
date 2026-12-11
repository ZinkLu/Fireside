"""An AI seat's notebook (#180): kept with write_note, read as my_note after each turn's prompt.

The notebook as it stands follows the turn's prompt behind a cache point, in that turn's requests only. The stored
session keeps the prompt without it, so the next turn repeats the earlier prompts byte for byte and reads only the
latest notebook, and the provider's cached prefix ends right before the notebook. The trace keeps every request as it
was sent. The live attributes stay in the prompt, so the stored conversation records how they changed.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx
import pytest
from pydantic_ai.messages import CachePoint, ModelMessage, ModelMessagesTypeAdapter, ModelRequest, UserPromptPart

from fireside.agents.host import AgentHost
from fireside.llm._pai import _TestModelFunction, get_current_metering, prompt_cache_key
from fireside.llm.config import LlmConfig, ModelConfig, ProviderConfig
from fireside.llm.gateway import build_gateway
from fireside.llm.secrets import InMemorySecretsStore
from fireside.llm.testing import TestProviderControl
from fireside.models.agents import AgentTrace
from fireside.models.ids import GameId
from fireside.models.llm import CallContext, Purpose
from fireside.models.play import Seat
from fireside.store.orm.transaction import transaction_scope
from tests.support.cjk import BELFRY, HIDDEN
from tests.support.openai_responses import responses_reply

PROMISE = "Promised the ferryman a coin."
LIE = "The ferryman lied about the coin."
SPEECH = "<speech>Hold the lamp steady.</speech>"


@pytest.fixture
def wire(monkeypatch) -> list[list[ModelMessage]]:
    """Every seat-turn request the offline model answers, as pydantic-ai handed it over."""
    seen: list[list[ModelMessage]] = []
    answer = _TestModelFunction.__call__

    def record(self, messages, info, *, apply_latency=True):
        if get_current_metering().purpose == Purpose.seat_turn:
            seen.append(list(messages))
        return answer(self, messages, info, apply_latency=apply_latency)

    monkeypatch.setattr(_TestModelFunction, "__call__", record)
    return seen


@dataclass
class Traces:
    """A trace sink that keeps every trace it is given."""

    recorded: list[AgentTrace] = field(default_factory=list)

    async def record(self, trace: AgentTrace) -> None:
        self.recorded.append(trace)


@pytest.fixture
def traces(bench, monkeypatch) -> Traces:
    sink = Traces()
    monkeypatch.setattr(bench.turns.agent_host, "traces", sink)
    return sink


def _replies(*replies: str) -> None:
    """Answer the seat's requests with these replies in order, then with a line of speech."""
    queue = list(replies)
    TestProviderControl.register_responder(Purpose.seat_turn, lambda messages, seed: queue.pop(0) if queue else SPEECH)


def _write_note(markdown: str) -> str:
    return json.dumps({"tool_name": "write_note", "arguments": {"markdown": markdown}})


async def _turn(bench, game_id: GameId, seat: Seat) -> None:
    """Give the seat the floor and run its AI turn."""
    async with bench.env.write():
        await bench.table.call_on(game_id, [seat.id])
    async with bench.env.read():
        await bench.turns.run(game_id, seat.id)


async def _stored(bench, seat: Seat) -> str:
    async with bench.env.read() as repos:
        session = await repos.conversation_windows.get(seat.id)
    assert session is not None
    return session.messages_json


def _prompts(messages: list[ModelMessage]) -> list[object]:
    """The content of every user prompt in a conversation, in order."""
    return [
        part.content
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, UserPromptPart)
    ]


def _loaded(messages_json: str) -> list[ModelMessage]:
    return ModelMessagesTypeAdapter.validate_json(messages_json)


def _note(markdown: str) -> str:
    return json.dumps({"my_note": markdown}, ensure_ascii=False)


async def test_a_turn_sends_the_notebook_behind_a_cache_point_and_stores_its_prompt_without_it(bench, wire, traces):
    game = await bench.open(bench.human_gm())
    mara = (await bench.seats(game.id))["Mara"]
    notebook = f"{PROMISE} {BELFRY}{HIDDEN}"
    async with bench.env.write():
        await bench.table.write_note(game.id, mara.id, notebook)
        await bench.table.narrate(game.id, "The bell tolls.")
    _replies(SPEECH)
    await _turn(bench, game.id, mara)
    (request,) = wire
    ((prompt, point, my_note),) = _prompts(request)
    # The notebook as it stands follows the prompt past a cache point that ends the prompt, written the way the prompt
    # is, with its text as the seat wrote it.
    assert point == CachePoint() and my_note == _note(notebook) and BELFRY in my_note
    delta = json.loads(prompt)
    assert "my_note" not in delta and PROMISE not in prompt
    assert delta["my_live_attributes"]["hp"] == 10
    assert [event["text"] for event in delta["events"]] == ["The bell tolls."]
    # The stored session keeps the bare prompt: no cache point and no notebook.
    stored = await _stored(bench, mara)
    assert _prompts(_loaded(stored)) == [prompt]
    assert "cache-point" not in stored and PROMISE not in stored
    # The trace keeps the request as it was sent, notebook included.
    (trace,) = traces.recorded
    assert trace.seat_id == mara.id and trace.messages_json is not None
    assert _prompts(_loaded(trace.messages_json)) == [[prompt, CachePoint(), my_note]]


async def test_an_empty_notebook_leaves_the_prompt_bare_and_the_trace_equal_to_the_session(bench, wire, traces):
    game = await bench.open(bench.human_gm())
    seats = await bench.seats(game.id)
    quinn, mara = seats["Quinn"], seats["Mara"]
    async with bench.env.write():
        # Blank space alone counts as an empty notebook.
        await bench.table.write_note(game.id, mara.id, " \n\n ")
    _replies(SPEECH, SPEECH)
    await _turn(bench, game.id, quinn)
    await _turn(bench, game.id, mara)
    for request, seat in zip(wire, (quinn, mara), strict=True):
        (prompt,) = _prompts(request)
        assert isinstance(prompt, str) and "my_note" not in prompt
        (trace,) = [trace for trace in traces.recorded if trace.seat_id == seat.id]
        assert trace.messages_json == await _stored(bench, seat)


async def test_the_next_turn_resends_the_stored_conversation_and_reads_only_the_latest_notebook(bench, wire):
    game = await bench.open(bench.human_gm())
    mara = (await bench.seats(game.id))["Mara"]
    async with bench.env.write():
        await bench.table.write_note(game.id, mara.id, PROMISE)
    # In her first turn she rewrites her notebook before she speaks.
    _replies(_write_note(LIE), SPEECH, SPEECH)
    await _turn(bench, game.id, mara)
    first = _loaded(await _stored(bench, mara))
    async with bench.env.write():
        await bench.table.narrate(game.id, "The bell tolls twice.")
        await bench.table.set_state(game.id, "Mara", "hp", 4)
    await _turn(bench, game.id, mara)
    opening, follow_up, later = wire
    # Within her first turn, the request after her write still carries the notebook the turn started with.
    ((prompt, _, my_note),) = _prompts(opening)
    assert _prompts(follow_up) == [[prompt, CachePoint(), my_note]] and my_note == _note(PROMISE)
    # The next turn sends the stored conversation byte for byte, then its own prompt and the notebook as it now stands.
    assert ModelMessagesTypeAdapter.dump_json(later[:-1]) == ModelMessagesTypeAdapter.dump_json(first)
    assert _prompts(later)[0] == prompt
    ((delta, point, latest),) = _prompts(later[-1:])
    assert point == CachePoint() and latest == _note(LIE)
    # The notebook the first turn started with is gone; her own write is in her history only as the call she made.
    assert PROMISE not in ModelMessagesTypeAdapter.dump_json(later).decode()
    events = json.loads(delta)["events"]
    assert "The bell tolls twice." in [event["text"] for event in events]
    assert all(event["kind"] != "note" for event in events)
    # Her live attributes stay in each stored prompt, so the conversation records how they changed.
    stored = _prompts(_loaded(await _stored(bench, mara)))
    assert [json.loads(text)["my_live_attributes"]["hp"] for text in stored] == [10, 4]


# ---------------------------------------------------------------- what each provider receives


def _anthropic(body: dict, content: list[dict]) -> httpx.Response:
    """An Anthropic reply with these content blocks, streamed when the request streams."""
    stop = "tool_use" if any(block["type"] == "tool_use" for block in content) else "end_turn"
    usage = {"input_tokens": 10, "output_tokens": 3}
    message = {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": body["model"],
        "content": content,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": usage,
    }
    if not body.get("stream"):
        return httpx.Response(200, json=message)
    opened = {**message, "content": [], "stop_reason": None, "usage": {**usage, "output_tokens": 0}}
    events: list[tuple[str, dict]] = [("message_start", {"type": "message_start", "message": opened})]
    for index, block in enumerate(content):
        if block["type"] == "text":
            start, delta = {**block, "text": ""}, {"type": "text_delta", "text": block["text"]}
        else:
            start, delta = (
                {**block, "input": {}},
                {"type": "input_json_delta", "partial_json": json.dumps(block["input"])},
            )
        events += [
            ("content_block_start", {"type": "content_block_start", "index": index, "content_block": start}),
            ("content_block_delta", {"type": "content_block_delta", "index": index, "delta": delta}),
            ("content_block_stop", {"type": "content_block_stop", "index": index}),
        ]
    stopped = {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": usage}
    events += [("message_delta", stopped), ("message_stop", {"type": "message_stop"})]
    sse = "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events)
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=sse)


def _openai(body: dict) -> httpx.Response:
    """An OpenAI chat completion that speaks, streamed when the request streams."""
    if body.get("stream"):
        chunk = {
            "id": "chatcmpl-1",
            "object": "chat.completion.chunk",
            "created": 1700000000,
            "model": body["model"],
            "choices": [{"index": 0, "delta": {"role": "assistant", "content": SPEECH}, "finish_reason": "stop"}],
        }
        sse = f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n"
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=sse)
    return httpx.Response(
        200,
        json={
            "id": "chatcmpl-1",
            "object": "chat.completion",
            "created": 1700000000,
            "model": body["model"],
            "choices": [{"index": 0, "message": {"role": "assistant", "content": SPEECH}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 3, "total_tokens": 13},
        },
    )


def _provider(
    bench, monkeypatch, config: LlmConfig, secrets: dict[str, str], respond: Callable[[dict], httpx.Response]
) -> list[dict]:
    """Send the table's model calls through the real provider adapter to `respond`; return the request bodies."""
    bodies: list[dict] = []

    def handle(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return respond(bodies[-1])

    gateway = build_gateway(
        config,
        repos=bench.env.repos,
        transaction=transaction_scope,
        clock=bench.env.clock,
        secrets=InMemorySecretsStore(secrets),
        transport=httpx.MockTransport(handle),
    )
    monkeypatch.setattr(bench.turns, "agent_host", AgentHost(gateway, windows=bench.windows))
    return bodies


def _marks(body: dict) -> list[tuple[int, int]]:
    """Where an Anthropic request's messages carry cache_control, as (message, block) positions."""
    return [
        (at, index)
        for at, message in enumerate(body["messages"])
        for index, block in enumerate(message["content"])
        if "cache_control" in block
    ]


@pytest.mark.parametrize("cached", [True, False], ids=["prompt-cache", "no-prompt-cache"])
async def test_anthropic_caches_each_turn_up_to_its_prompt_and_never_the_notebook(bench, monkeypatch, cached):
    replies = [
        [{"type": "tool_use", "id": "toolu_1", "name": "write_note", "input": {"markdown": LIE}}],
        [{"type": "text", "text": SPEECH}],
        [{"type": "text", "text": SPEECH}],
    ]
    config = _official("anthropic", "claude-sonnet-5-5", prompt_cache=cached)
    bodies = _provider(
        bench, monkeypatch, config, {"anthropic": "sk-ant-test"}, lambda b: _anthropic(b, replies.pop(0))
    )
    game = await bench.open(bench.human_gm())
    mara = (await bench.seats(game.id))["Mara"]
    async with bench.env.write():
        await bench.table.write_note(game.id, mara.id, PROMISE)
    # Her first turn rewrites the notebook and then speaks; her second only speaks.
    await _turn(bench, game.id, mara)
    async with bench.env.write():
        await bench.table.narrate(game.id, "The bell tolls twice.")
    await _turn(bench, game.id, mara)
    opening, follow_up, later = bodies
    prompt, note = opening["messages"][-1]["content"]
    assert note == {"type": "text", "text": _note(PROMISE)}
    # The next turn repeats her first prompt as it was cached, without its notebook, and sends only the latest one.
    assert later["messages"][0]["content"] == [{"type": "text", "text": prompt["text"]}]
    assert later["messages"][-1]["content"][1] == {"type": "text", "text": _note(LIE)}
    assert PROMISE not in json.dumps(later)
    if not cached:
        # Without prompt caching configured nothing is marked, the prompt's own cache point included.
        assert all("cache_control" not in json.dumps(body) for body in bodies)
        assert "cache_control" not in prompt
        return
    # The instructions and the tools are cached, and each turn's conversation up to the end of its own prompt: the
    # notebook after it never is, nor anything that follows it within the turn.
    for body in bodies:
        assert body["system"][-1]["cache_control"]["type"] == "ephemeral"
        assert body["tools"][-1]["cache_control"]["type"] == "ephemeral"
    assert prompt["cache_control"]["type"] == "ephemeral"
    assert _marks(opening) == [(0, 0)] and _marks(follow_up) == [(0, 0)]
    assert follow_up["messages"][0]["content"] == [prompt, note]
    assert _marks(later) == [(len(later["messages"]) - 1, 0)]


def _official(provider: str, model_name: str, *, prompt_cache: bool = False, thinking: bool | None = None) -> LlmConfig:
    model_id = f"{provider}:{model_name}"
    return LlmConfig(
        model=model_id,
        prompt_cache=prompt_cache,
        thinking=thinking,
        providers={provider: ProviderConfig(kind=provider)},  # type: ignore[arg-type] - Official test providers.
        models={model_id: ModelConfig(provider=provider, model=model_name)},
    )


def _compatible(name: str, base_url: str, model_name: str) -> LlmConfig:
    model_id = f"{name}:{model_name}"
    return LlmConfig(
        model=model_id,
        prompt_cache=True,
        providers={name: ProviderConfig(kind="openai_compatible", base_url=base_url, local=False)},
        models={model_id: ModelConfig(provider=name, model=model_name, tools=True)},
    )


@pytest.mark.parametrize(
    ("config", "secrets", "breakpoint"),
    [
        # OpenAI's own models take the Responses API whatever their reasoning setting.
        (_official("openai", "gpt-6-luna", prompt_cache=True, thinking=False), {"openai": "sk-test"}, True),
        (_official("openai", "gpt-6-luna", prompt_cache=True), {"openai": "sk-test"}, True),
        (_official("openai", "gpt-6-luna"), {"openai": "sk-test"}, True),
        (_official("openai", "gpt-4.1-mini", prompt_cache=True), {"openai": "sk-test"}, False),
        # Compatible endpoints take Chat Completions, even for an OpenAI model name.
        (_compatible("proxy", "https://proxy.example/v1", "gpt-6-luna"), {"proxy": "test-proxy-key"}, True),
        (
            _compatible("custom-cloud", "https://api.deepseek.com", "deepseek-flash"),
            {"custom-cloud": "dummy-deepseek-test-key"},
            False,
        ),
    ],
    ids=["luna-thinking-off", "luna", "luna-implicit-cache", "gpt-4.1-mini", "compatible-luna", "deepseek"],
)
async def test_openai_compatible_requests_repeat_each_prompt_and_send_the_notebook_as_a_second_part(
    bench, monkeypatch, config, secrets, breakpoint
):
    def reply(body):
        return responses_reply(body, SPEECH) if "input" in body else _openai(body)

    bodies = _provider(bench, monkeypatch, config, secrets, reply)
    game = await bench.open(bench.human_gm())
    mara = (await bench.seats(game.id))["Mara"]
    async with bench.env.write():
        await bench.table.write_note(game.id, mara.id, PROMISE)
    await _turn(bench, game.id, mara)
    async with bench.env.write():
        await bench.table.narrate(game.id, "The bell tolls twice.")
        await bench.table.write_note(game.id, mara.id, LIE)
    await _turn(bench, game.id, mara)
    first, second = bodies
    responses = "openai" in config.providers
    assert all(("input" in body) is responses for body in bodies)
    # A model that takes explicit cache breakpoints gets one at the end of the prompt; the others read the same text
    # parts, which OpenAI and DeepSeek both accept as user content.
    mark = {"prompt_cache_breakpoint": {"mode": "explicit"}} if breakpoint else {}
    history, text_part = ("input", "input_text") if responses else ("messages", "text")
    prompt = first[history][-1]["content"][0]["text"]
    assert first[history][-1] == {
        "role": "user",
        "content": [{"type": text_part, "text": prompt, **mark}, {"type": text_part, "text": _note(PROMISE)}],
    }
    assert json.dumps(first).count("prompt_cache_breakpoint") == len(mark)
    # The next request repeats the first prompt as the plain string it was stored as, so the prefix it shares with the
    # first request runs to the end of that prompt, and it sends only the latest notebook.
    assert {"role": "user", "content": prompt} in second[history]
    assert second[history][-1]["content"][1] == {"type": text_part, "text": _note(LIE)}
    assert PROMISE not in json.dumps(second)
    if config.models:
        return
    if not config.prompt_cache:
        assert all("prompt_cache_key" not in body for body in bodies)
        return
    key = prompt_cache_key(CallContext(game_id=game.id, seat_id=mara.id), Purpose.seat_turn)
    assert first["prompt_cache_key"] == second["prompt_cache_key"] == key
