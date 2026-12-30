"""The reminder that ends a turn once a human player has written in another script than the adventure.

The rule to follow the player's language stays in the frozen instructions. The reminder names the script of the player's
latest words and repeats them after everything else the turn reads. While every player writes the adventure's script
there is none, so such a table sends what it always did. The reminder travels in the turn alone: the instructions, the
tool catalogue and the stored conversation ahead of it stay byte-identical, and it never moves the point where a cached
prefix ends.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

import pytest
from pydantic_ai.messages import CachePoint, ModelMessage, ModelMessagesTypeAdapter, ModelRequest, UserPromptPart

from fireside_llm._pai import _TestModelFunction, get_current_metering
from fireside_llm.testing import TestProviderControl
from fireside_models.ids import GameId, SeatId
from fireside_models.llm import Purpose
from fireside_play.service.turns import TABLE_LANGUAGE_CHARS, language_reminder
from tests.support.cjk import BELFRY, HIDDEN, UNDER
from tests.support.public_output import narration

LID = "I lift the lid."
#: The same kind of line from a player who writes Chinese at the bench's English adventure.
HAN_LID = f"{BELFRY}{UNDER}{HIDDEN}"
SPEECH = "<speech>Hold the lamp steady.</speech>"


def _reminder(words: str, script: str = "CJK") -> str:
    return f"The player's language, in {script} script, unless they asked for another: {words}"


def _prompts(messages: list[ModelMessage]) -> list[object]:
    return [
        part.content
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, UserPromptPart)
    ]


@dataclass(frozen=True)
class Request:
    """The first request of a turn, as pydantic-ai handed it to the offline model."""

    purpose: Purpose
    messages: list[ModelMessage]
    instructions: str | None
    tools: str

    @property
    def prompt(self) -> object:
        return _prompts(self.messages)[-1]

    @property
    def delta(self) -> dict:
        """The turn's prompt, which must be bare: a cache point would mean the reminder cut the cached prefix."""
        assert isinstance(self.prompt, str)
        return json.loads(self.prompt)

    @property
    def history(self) -> bytes:
        return ModelMessagesTypeAdapter.dump_json(self.messages[:-1])


@pytest.fixture
def wire(monkeypatch) -> list[Request]:
    seen: list[Request] = []
    answer = _TestModelFunction.__call__

    def record(self, messages, info, *, apply_latency=True):
        if _prompts(messages[-1:]):
            tools = json.dumps([[t.name, t.description, t.parameters_json_schema] for t in info.function_tools])
            seen.append(Request(get_current_metering().purpose, list(messages), info.instructions, tools))
        return answer(self, messages, info, apply_latency=apply_latency)

    monkeypatch.setattr(_TestModelFunction, "__call__", record)
    return seen


def _gm(*speakers: tuple[str, ...]) -> None:
    """Script the Narrator: each beat hands the floor to these speakers, then narrates."""
    steps: list[str] = []
    for names in speakers:
        handoff = {"tool_name": "handoff", "arguments": {"kind": "speak", "speakers": list(names)}}
        steps += [json.dumps(handoff), narration("A bell rings.")]
    TestProviderControl.register_responder(Purpose.gm_turn, lambda messages, seed: steps.pop(0))


async def _say(bench, game_id: GameId, seat_id: SeatId, line: str) -> None:
    """Give a human player the floor and publish the player's line."""
    async with bench.env.write():
        await bench.table.call_on(game_id, [seat_id])
        await bench.table.post(game_id, seat_id, speech=line)


async def _turn(bench, game_id: GameId, seat_id: SeatId) -> None:
    async with bench.env.write():
        await bench.table.call_on(game_id, [seat_id])
    async with bench.env.read():
        await bench.turns.run(game_id, seat_id)


async def _stored(bench, seat_id: SeatId) -> bytes:
    async with bench.env.read() as repos:
        session = await repos.conversation_windows.get(seat_id)
    return ModelMessagesTypeAdapter.dump_json(ModelMessagesTypeAdapter.validate_json(session.messages_json))


async def test_a_player_who_writes_another_script_is_the_last_thing_every_kind_of_turn_reads(bench, wire):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    TestProviderControl.register_responder(Purpose.seat_turn, lambda messages, seed: SPEECH)
    _gm(("Mara",), ("the ferryman", "Quinn"))
    assert await bench.step(game.id) == "gm"
    await _say(bench, game.id, seats["Mara"].id, HAN_LID)
    assert [await bench.step(game.id) for _ in range(3)] == ["gm", "voice", "seat"]
    opening, beat, voice, seat = [request for request in wire if request.purpose != Purpose.gm_prep]
    # Nobody has spoken at the opening, so the first beat reads what it always did.
    assert list(opening.delta) == ["beat", "scene", "director_brief_update", "events"]
    assert (beat.purpose, voice.purpose, seat.purpose) == (Purpose.gm_turn, Purpose.gm_voice, Purpose.seat_turn)
    assert list(beat.delta) == ["beat", "scene", "events", "table_language"]
    assert list(voice.delta)[-2:] == ["task", "table_language"]
    assert list(seat.delta) == ["scene", "my_live_attributes", "events", "table_language"]
    for request in (beat, voice, seat):
        assert request.delta["table_language"] == _reminder(HAN_LID)
    # The Director writes for the host alone and is not reminded.
    assert all("table_language" not in str(request.prompt) for request in wire if request.purpose == Purpose.gm_prep)


async def test_a_language_switch_changes_the_tail_and_nothing_before_it(bench, wire):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    mara, quinn, gm = seats["Mara"], seats["Quinn"], seats["GM"]
    TestProviderControl.register_responder(Purpose.seat_turn, lambda messages, seed: SPEECH)
    _gm(("Mara",), *[("Quinn",)] * 6)
    assert await bench.step(game.id) == "gm"
    stored = {gm.id: await _stored(bench, gm.id), quinn.id: b"[]"}
    # The adventure is in English. An exclamation or a bare name shows no language, so the last telling line stands.
    # Once a line in the other script was named, the stored conversation keeps it, so the way back is named too.
    han = _reminder(HAN_LID)
    back = _reminder("Open it.", "LATIN")
    lines = {LID: None, BELFRY: None, HAN_LID: han, "Go, go!": han, "Quinn?": han, "Open it.": back}
    for line, reminder in lines.items():
        await _say(bench, game.id, mara.id, line)
        assert [await bench.step(game.id) for _ in range(2)] == ["gm", "seat"]
        for reader, request in zip((gm, quinn), wire[-2:], strict=True):
            assert request.delta.get("table_language") == reminder
            # Each turn resends the conversation its last turn stored, reminders included, byte for byte.
            assert request.history == stored[reader.id]
            stored[reader.id] = await _stored(bench, reader.id)
    for purpose in (Purpose.gm_turn, Purpose.seat_turn):
        assert len({(r.instructions, r.tools) for r in wire if r.purpose == purpose}) == 1


async def test_a_notebook_keeps_the_reminder_behind_the_cache_point_and_out_of_the_session(bench, wire):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    quinn = seats["Quinn"]
    TestProviderControl.register_responder(Purpose.seat_turn, lambda messages, seed: SPEECH)
    async with bench.env.write():
        await bench.table.write_note(game.id, quinn.id, "The lid is loose.")
    await _say(bench, game.id, seats["Mara"].id, HAN_LID)
    await _turn(bench, game.id, quinn.id)
    prompt, point, tail = wire[-1].prompt
    # The notebook is written in another language, so the reminder follows it instead of preceding it.
    assert point == CachePoint() and "table_language" not in json.loads(prompt)
    assert list(json.loads(tail).items()) == [
        ("my_note", "The lid is loose."),
        ("table_language", _reminder(HAN_LID)),
    ]
    assert b"table_language" not in await _stored(bench, quinn.id)


async def test_a_seat_is_reminded_only_of_words_it_was_there_to_hear(bench, wire):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    mara, quinn = seats["Mara"], seats["Quinn"]
    TestProviderControl.register_responder(Purpose.seat_turn, lambda messages, seed: SPEECH)
    async with bench.env.write():
        await bench.table.set_scene(game.id, remove_members=[quinn.id])
    await _say(bench, game.id, mara.id, HAN_LID)
    async with bench.env.write():
        # Table talk is a human's own voice but no part of the stage.
        await bench.table.table_talk(game.id, f"{HAN_LID}{HAN_LID}", sender=mara.id)
        await bench.table.set_scene(game.id, add_members=[quinn.id])
    await _turn(bench, game.id, quinn.id)
    assert "table_language" not in wire[-1].delta and HAN_LID not in str(wire[-1].prompt)


@pytest.mark.parametrize(
    ("home", "lines", "script"),
    [
        ("CJK", [LID], "LATIN"),
        ("LATIN", [HAN_LID], "CJK"),
        # Both write the same script: which of its languages they use is left to the instructions.
        ("LATIN", ["Je soulève le couvercle."], None),
        # Rule terms and names from the other script do not make a line foreign to its adventure.
        ("CJK", [f"{HAN_LID} Lantern of Revealing"], None),
        # The latest line decides, and after a change of script it is always named.
        ("CJK", [HAN_LID, LID], "LATIN"),
        ("CJK", [LID, HAN_LID], "CJK"),
        ("CJK", [LID, f"{HAN_LID} Lantern of Revealing, Dexterity saving throw"], "CJK"),
        # Nothing to tell by.
        ("", [LID], None),
        ("CJK", [], None),
    ],
)
def test_the_reminder_names_the_latest_script_once_one_differs_from_the_adventure(home, lines, script):
    assert language_reminder(home, lines) == (_reminder(lines[-1], script) if script else "")


def test_the_reminder_quotes_one_short_line():
    quoted = language_reminder("CJK", ["I climb down.\n\n" + "The rope is long. " * 20]).partition("another: ")[2]
    assert quoted.startswith("I climb down. The rope is long.") and len(quoted) == TABLE_LANGUAGE_CHARS
