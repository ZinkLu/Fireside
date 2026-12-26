"""The front-stage GM's notebook (#209): kept with write_note or at the GM desk, read as my_note after each beat.

Like an AI seat's (#180), the GM's notebook as it stands follows its beat's prompt behind a cache point, in that beat's
requests only, and the stored session keeps the prompt without it. The GM's own notebook writes, by its AI or by a human
at the GM desk, are no stage events for it, so no stale copy of the notebook settles into its conversation; the seats'
notebook writes still reach it. A voice fork repeats the GM's stored conversation with a tail of its own and sends no
notebook. The Director brief arrives in the durable prompt as director_brief_update. Only visible clues
are attached to a summary.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

import pytest
from fireside_kernel.errors import DomainError, ErrorCode
from pydantic_ai.messages import CachePoint, ModelMessage, ModelMessagesTypeAdapter, ModelRequest, UserPromptPart

from fireside_llm._pai import _TestModelFunction, get_current_metering
from fireside_llm.testing import TestProviderControl
from fireside_models.agents import AgentTrace
from fireside_models.ids import GameId, SeatId
from fireside_play.service.agent_tools import private_records
from fireside_models.llm import Purpose
from tests.support.public_output import narration

PROMISE = "Promised the ferryman a coin."
LIE = "The ferryman lied about the coin."
DRAFT = "Maybe the ferryman is honest."
DESK = "The ferryman is the thief; let the players find his ledger first."
BRIEF = "## Now\nThe ferry waits at the pier."
STOP = DomainError(ErrorCode.E_INTERRUPTED, "The server stopped mid-beat.")


def _prompts(messages: list[ModelMessage]) -> list[object]:
    """The content of every user prompt in a conversation, in order."""
    return [
        part.content
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, UserPromptPart)
    ]


@dataclass(frozen=True)
class Request:
    """One model request as pydantic-ai handed it to the offline model."""

    purpose: Purpose
    messages: list[ModelMessage]

    @property
    def opens(self) -> bool:
        """Whether the request opens its turn: its newest message holds the turn's prompt."""
        return bool(_prompts(self.messages[-1:]))

    @property
    def prompt(self) -> object:
        """The turn's prompt as this request sent it."""
        return _prompts(self.messages)[-1]

    @property
    def history(self) -> bytes:
        """Everything before the turn's prompt, serialized as the session stores it."""
        return ModelMessagesTypeAdapter.dump_json(self.messages[:-1])

    @property
    def sent(self) -> str:
        return ModelMessagesTypeAdapter.dump_json(self.messages).decode()


@pytest.fixture
def wire(monkeypatch) -> list[Request]:
    """Every request the offline model answers, as pydantic-ai handed it over."""
    seen: list[Request] = []
    answer = _TestModelFunction.__call__

    def record(self, messages, info, *, apply_latency=True):
        seen.append(Request(get_current_metering().purpose, list(messages)))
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


def _gm(*steps: object) -> None:
    """Script the front-stage GM: each request takes the next step, and any later request narrates.

    A step is a tool call, a reply, or an exception that fails its request as a stopped server would.
    """
    queue = list(steps)

    def respond(messages, seed) -> str:
        step = queue.pop(0) if queue else narration("The fog thickens over the water.")
        if isinstance(step, Exception):
            raise step
        return step if isinstance(step, str) else json.dumps(step)

    TestProviderControl.register_responder(Purpose.gm_turn, respond)


def _write_note(markdown: str) -> dict:
    return {"tool_name": "write_note", "arguments": {"markdown": markdown}}


def _handoff(*speakers: str) -> dict:
    return {"tool_name": "handoff", "arguments": {"kind": "speak", "speakers": list(speakers)}}


def _beats(wire: list[Request]) -> list[list[Request]]:
    """The front-stage GM's beats, each as the requests it sent, in order."""
    beats: list[list[Request]] = []
    for request in wire:
        if request.purpose == Purpose.gm_turn:
            if request.opens:
                beats.append([])
            beats[-1].append(request)
    return beats


def _note(markdown: str) -> str:
    return json.dumps({"my_note": markdown}, ensure_ascii=False)


def _events(prompt: str) -> list[tuple[str, str, str]]:
    """The stage events a beat's prompt delivered, by kind, author and text."""
    return [(event["kind"], event["author"], event["text"]) for event in json.loads(prompt)["events"]]


async def _speak(bench, game_id: GameId, seat_id: SeatId, line: str) -> None:
    async with bench.env.write():
        await bench.table.post(game_id, seat_id, speech=line)


async def _session(bench, seat_id: SeatId):
    async with bench.env.read() as repos:
        return await repos.conversation_windows.get(seat_id)


async def _stored(bench, seat_id: SeatId) -> str:
    session = await _session(bench, seat_id)
    assert session is not None
    return session.messages_json


def _loaded(messages_json: str) -> list[ModelMessage]:
    return ModelMessagesTypeAdapter.validate_json(messages_json)


async def test_a_beat_reads_the_notebook_its_last_beat_wrote_behind_a_cache_point_and_stores_its_prompt_bare(
    bench, wire, traces
):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]
    _gm(
        _write_note(PROMISE),
        _handoff("Mara"),
        narration("The ferry bumps against the pier."),
        _handoff("Mara"),
        narration("The ferryman counts his coins."),
    )
    assert await bench.step(game.id) == "gm"
    await _speak(bench, game.id, mara.id, "We board.")
    assert await bench.step(game.id) == "gm"
    opening, later = _beats(wire)
    # With an empty notebook a beat sends its bare prompt; the notebook it writes waits for its next beat.
    assert all(isinstance(request.prompt, str) for request in opening)
    # The next beat reads the notebook as it stands, behind a cache point that ends the prompt, in every request.
    prompt, point, my_note = later[0].prompt
    assert point == CachePoint() and my_note == _note(PROMISE)
    assert all(request.prompt == [prompt, point, my_note] for request in later)
    assert "my_note" not in json.loads(prompt) and PROMISE not in prompt
    assert _events(prompt) == [("speech", "Mara", "We board.")]
    # The stored session keeps both prompts bare: no cache point and no notebook. The notebook's one copy in the
    # stored conversation is the write_note call that wrote it.
    stored = await _stored(bench, gm.id)
    assert _prompts(_loaded(stored)) == [opening[0].prompt, prompt]
    assert "cache-point" not in stored and stored.count(PROMISE) == 1
    # The trace keeps the beat's requests as they were sent, notebook included.
    beats = [trace for trace in traces.recorded if trace.purpose == Purpose.gm_turn]
    assert [trace.seat_id for trace in beats] == [gm.id, gm.id] and beats[1].messages_json is not None
    assert _prompts(_loaded(beats[1].messages_json))[-1] == [prompt, CachePoint(), my_note]


async def test_gm_desk_edits_reach_the_next_beat_only_as_its_latest_notebook_and_never_as_stage_events(bench, wire):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]
    _gm(
        _handoff("Mara"),
        narration("The ferry bumps against the pier."),
        _write_note(LIE),
        _handoff("Mara"),
        narration("The ferryman counts his coins."),
        _handoff("Mara"),
        narration("The fog lifts."),
    )
    assert await bench.step(game.id) == "gm"
    # Between two beats a human at the GM desk revises the GM's notebook twice, and Mara keeps her own notebook.
    async with bench.env.write():
        await bench.table.write_note(game.id, gm.id, DRAFT)
        await bench.table.write_note(game.id, gm.id, DESK)
        await bench.table.write_note(game.id, mara.id, PROMISE)
        await bench.table.post(game.id, mara.id, speech="We board.")
    assert await bench.step(game.id) == "gm"
    before = await _stored(bench, gm.id)
    await _speak(bench, game.id, mara.id, "Row for the far shore.")
    assert await bench.step(game.id) == "gm"
    _, revised, later = _beats(wire)
    prompt, point, my_note = revised[0].prompt
    assert point == CachePoint() and my_note == _note(DESK)
    # The desk's revisions are the GM's own notebook writes, so they are no stage events for it; a seat's notebook
    # write still reaches the GM as that seat's note.
    assert _events(prompt) == [("note", "Mara", PROMISE), ("speech", "Mara", "We board.")]
    assert DRAFT not in revised[0].sent
    # The GM rewrites its notebook mid-beat; the rest of that beat still reads the notebook it started with.
    assert all(request.prompt == [prompt, point, my_note] for request in revised)
    # The next beat sends the stored conversation byte for byte and reads only the notebook as it now stands.
    assert later[0].history == ModelMessagesTypeAdapter.dump_json(_loaded(before))
    assert later[0].prompt[1:] == [CachePoint(), _note(LIE)]
    assert ("speech", "Mara", "Row for the far shore.") in _events(later[0].prompt[0])
    # The desk's notebook only ever followed a prompt, so no copy of it settled into the conversation.
    assert DESK not in later[0].sent and DESK not in await _stored(bench, gm.id)


async def test_an_interrupted_beats_notebook_write_reaches_the_retry_as_my_note_and_not_as_a_stage_event(bench, wire):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]
    _gm(
        _handoff("Mara"),
        narration("The ferry bumps against the pier."),
        _write_note(PROMISE),
        STOP,
        _handoff("Mara"),
        narration("The ferryman counts his coins."),
    )
    assert await bench.step(game.id) == "gm"
    await _speak(bench, game.id, mara.id, "We board.")
    opened = await _session(bench, gm.id)
    cursor = await bench.env.repos.seat_turn_cursors.get(gm.id)
    with pytest.raises(DomainError) as stopped:
        await bench.step(game.id)
    assert stopped.value.code == ErrorCode.E_INTERRUPTED
    # The stopped attempt kept its notebook write but never saved its session, so the write lies past the horizon.
    assert (await bench.seats(game.id))["GM"].note == PROMISE
    assert await _session(bench, gm.id) == opened
    (written,) = [e for e in await bench.visible(game.id, None) if e.kind == "note" and e.author_seat_id == gm.id]
    assert cursor is not None and written.seq > cursor.last_synced_seq
    assert await bench.env.repos.seat_turn_cursors.get(gm.id) == cursor
    assert await bench.step(game.id) == "gm"
    _, interrupted, retry = _beats(wire)
    assert isinstance(interrupted[0].prompt, str)
    # The retry reads the notebook the stopped attempt wrote as my_note, and only Mara's line as stage input.
    prompt, point, my_note = retry[0].prompt
    assert (point, my_note) == (CachePoint(), _note(PROMISE))
    assert _events(prompt) == [("speech", "Mara", "We board.")]
    assert PROMISE not in await _stored(bench, gm.id)


async def test_a_voice_fork_inherits_the_durable_brief_but_no_notebook(bench, wire):
    game = await bench.open(bench.me())
    gm = (await bench.seats(game.id))["GM"]
    TestProviderControl.register_responder(Purpose.gm_prep, lambda messages, seed: BRIEF)
    async with bench.env.write():
        await bench.table.write_note(game.id, gm.id, DESK)
    _gm(_handoff("the ferryman", "Mara"), narration("The ferry bumps against the pier."))
    assert [await bench.step(game.id) for _ in range(2)] == ["gm", "voice"]
    (beat,) = _beats(wire)
    (fork,) = [request for request in wire if request.purpose == Purpose.gm_voice]
    # The opening beat reads the Director's brief in its prompt, as before, and its notebook after the prompt.
    prompt, point, my_note = beat[0].prompt
    assert json.loads(prompt)["director_brief_update"] == BRIEF
    assert (point, my_note) == (CachePoint(), _note(DESK))
    # The fork sends the GM's stored conversation byte for byte and a bare tail of its own, without the notebook: the
    # notebook reached the beat only after its prompt, so the fork never reads it.
    assert fork.history == ModelMessagesTypeAdapter.dump_json(_loaded(await _stored(bench, gm.id)))
    assert isinstance(fork.prompt, str) and "my_note" not in json.loads(fork.prompt)
    assert DESK not in fork.sent
    async with bench.env.read():
        assert not await private_records(bench.table, gm.game_id, gm.id)


async def test_changed_live_state_reaches_the_gm_behind_a_cache_point_and_never_settles_into_history(bench, wire):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]
    _gm(
        _handoff("Mara"),
        narration("The harbor lantern flickers."),
        _handoff("Mara"),
        narration("The lantern burns steady."),
    )
    assert await bench.step(game.id) == "gm"
    async with bench.env.write():
        await bench.table.write_note(game.id, gm.id, PROMISE)
        await bench.table.set_state(game.id, "Mara", "hp", 8)
        await bench.table.post(game.id, mara.id, speech="I check my pack.")
    assert await bench.step(game.id) == "gm"
    opening, later = _beats(wire)
    assert all(isinstance(request.prompt, str) for request in opening)
    prompt, point, tail = later[0].prompt
    assert point == CachePoint()
    assert json.loads(tail) == {"my_note": PROMISE, "live_state": {"Mara": {"hp": 8}}}
    assert "live_state" not in json.loads(prompt)
    stored = await _stored(bench, gm.id)
    assert _prompts(_loaded(stored)) == [opening[0].prompt, prompt]
    assert all("live_state" not in p for p in _prompts(_loaded(stored))) and "cache-point" not in stored


async def test_ordinary_beats_replay_durable_brief_updates_byte_for_byte(bench, wire):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]
    TestProviderControl.register_responder(Purpose.gm_prep, lambda messages, seed: BRIEF)
    _gm(*[_handoff("Mara"), narration("A bell rings.")] * 4)
    async with bench.env.write():
        await bench.table.write_note(game.id, gm.id, DESK)
    prompts = []
    previous = b"[]"
    for index, expected in enumerate((BRIEF, None, LIE, None)):
        if index == 2:
            async with bench.env.write():
                await bench.table.write_director_brief(game.id, LIE, through_seq=0)
        if index:
            await _speak(bench, game.id, mara.id, f"Question {index}.")
        assert await bench.step(game.id) == "gm"
        request = _beats(wire)[-1][0]
        assert request.history == previous
        prompt, point, note = request.prompt
        assert (point, note) == (CachePoint(), _note(DESK))
        delta = json.loads(prompt)
        assert list(delta) == ["beat", "scene", *(["director_brief_update"] if expected else []), "events"]
        assert delta.get("director_brief_update") == expected
        prompts.append(prompt)
        saved = _loaded(await _stored(bench, gm.id))
        assert _prompts(saved) == prompts
        previous = ModelMessagesTypeAdapter.dump_json(saved)
