"""A turn's horizon and keys: what each turn reads, what it publishes and what a retried attempt finds.

A saved turn moves its session's horizon past every event committed so far, its own included, so the next turn neither
reads its own output again nor shares its tool keys. Stage input another writer committed while the turn ran still
reaches the next turn, once.
"""

from __future__ import annotations

import json
from contextlib import asynccontextmanager

import pytest
from fireside_kernel.errors import DomainError, ErrorCode

from fireside_llm.testing import TestProviderControl
from fireside_models.llm import Purpose
from fireside_models.play import GmAction, RollAction
from fireside_play.offline import VOICE_REPLY
from fireside_play.service.agent_tools import TurnTools
from tests.support.public_output import narration

GM = GmAction()
#: A roll for an unseated figure, word for word the same in every beat that makes it.
TAIL = {"tool_name": "roll_dice", "arguments": {"formula": "1d20", "actor": "Ferryman", "reason": "Spot the tail"}}
#: A calculated change, like the one to shared state that preceded the lost narration of issue #193.
FADED = {
    "tool_name": "calculate",
    "arguments": {"code": "set_doc('Tavern', 'footprints_faded', True)", "reason": "Trail fades"},
}
STOP = DomainError(ErrorCode.E_INTERRUPTED, "The server stopped mid-beat.")


def _handoff(kind: str, **arguments) -> dict:
    return {"tool_name": "handoff", "arguments": {"kind": kind, **arguments}}


class Script:
    """A scripted model: every request takes the next step, and each turn's prompt is kept as it was sent."""

    def __init__(self, prompt_start: str, *steps: object) -> None:
        self.prompt_start = prompt_start
        self.steps = list(steps)
        self.prompts: list[dict] = []

    def __call__(self, messages, seed) -> str:
        if messages[-1].content.startswith(self.prompt_start):
            self.prompts.append(json.loads(messages[-1].content.split("\n\n", 1)[0]))
        step = self.steps.pop(0) if self.steps else narration("The scene settles.")
        if isinstance(step, Exception):
            raise step
        return step if isinstance(step, str) else json.dumps(step)


def _read(prompt: dict) -> list[tuple[int, str]]:
    """The events a turn's prompt delivered, by sequence number and kind."""
    return [(event["seq"], event["kind"]) for event in prompt["events"]]


async def _session(bench, seat_id):
    async with bench.env.read() as repos:
        return await repos.seat_turn_cursors.get(seat_id)


async def _floor(bench, game_id):
    async with bench.env.read():
        return (await bench.games.game(game_id)).floor_queue


async def _stay_silent(bench, game_id, seat_id) -> tuple[int, str]:
    """Keep the seat silent on its turn; the GM's next beat reads the silence, by sequence number and kind."""
    async with bench.env.write():
        await bench.table.pass_turn(game_id, seat_id)
        return await bench.env.repos.game_events.last_seq(game_id), "system"


def _first(bench, write_first):
    """Make write_first commit once, before the turn's first write of its own."""
    write = TurnTools.write
    done: list[object] = []

    @asynccontextmanager
    async def first(self):
        if not done:
            async with bench.env.write():
                done.append(await write_first())
        async with write(self):
            yield

    return first, done


async def test_a_calculated_change_after_a_pass_leaves_the_next_beat_its_own_narration(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]
    check = {"seat": "Mara", "formula": "1d20", "reason": "Follow the trail", "basis": "No modifier applies."}
    script = Script(
        '{"beat"',
        _handoff("speak", speakers=["Mara"]),
        narration("The harbor bell rings."),
        FADED,
        TAIL,
        _handoff("speak", speakers=["Mara"]),
        narration("The footprints fade into the fog."),
        TAIL,
        _handoff("roll", rolls=[check]),
        narration("The trail goes cold at the pier."),
    )
    TestProviderControl.register_responder(Purpose.gm_turn, script)
    assert await bench.step(game.id) == "gm"
    opened, _ = await _stay_silent(bench, game.id, mara.id)
    assert await bench.step(game.id) == "gm"
    beat = [e for e in await bench.visible(game.id, None) if e.seq > opened]
    # The calculated change is the GM's own, like the calculation, the roll and the narration of its beat, and the
    # session's horizon moves past all of them.
    assert [(e.kind, e.author_seat_id) for e in beat] == [
        ("state", gm.id),
        ("calculation", gm.id),
        ("roll", gm.id),
        ("narration", gm.id),
    ]
    assert (await _session(bench, gm.id)).last_synced_seq == beat[-1].seq
    silence = await _stay_silent(bench, game.id, mara.id)
    assert await bench.step(game.id) == "gm"
    # Mara stayed silent, so that is all the next beat reads: none of the GM's own events come back to it.
    assert _read(script.prompts[2]) == [silence]
    events = await bench.visible(game.id, None)
    later = [e for e in events if e.seq > silence[0]]
    assert [e.kind for e in later] == ["roll", "narration", "system"]
    # Its narration is published once with its own text, and the last beat's narration is untouched.
    assert [e.text for e in events if e.kind == "narration"] == [
        "The harbor bell rings.",
        "The footprints fade into the fog.",
        "The trail goes cold at the pier.",
    ]
    assert next(e for e in events if e.id == beat[-1].id) == beat[-1]
    # The same roll in the next beat is a new roll, and its handoff asks for Mara's check exactly once.
    assert [e.id for e in events if e.kind == "roll"] == [beat[2].id, later[0].id]
    assert [e.seq for e in events if "requested_roll" in e.detail.mechanics] == [later[-1].seq]
    queue = await _floor(bench, game.id)
    assert isinstance(queue[0], RollAction) and queue[0].seat_id == mara.id and queue[1:] == (GM,)


async def test_stage_input_landing_mid_beat_reaches_the_next_beat_once_beside_the_voiced_lines(bench, monkeypatch):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]
    script = Script(
        '{"beat"',
        _handoff("speak", speakers=["Mara"]),
        narration("The harbor bell rings."),
        TAIL,
        _handoff("speak", speakers=["the ferryman", "Mara"]),
        narration("A lantern sways on the pier."),
        TAIL,
        _handoff("speak", speakers=["Mara"]),
        narration("The ferryman looks away."),
        _handoff("speak", speakers=["Mara"]),
        narration("Fog rolls in."),
    )
    voice = Script('{"voice"', VOICE_REPLY)
    TestProviderControl.register_responder(Purpose.gm_turn, script)
    TestProviderControl.register_responder(Purpose.gm_voice, voice)
    assert await bench.step(game.id) == "gm"
    await _stay_silent(bench, game.id, mara.id)
    # Before the beat commits anything of its own, a value is set by hand: stage input from another writer.
    first, desk = _first(bench, lambda: bench.table.set_state(game.id, "Tavern", "alarm", True))
    monkeypatch.setattr(TurnTools, "write", first)
    assert await bench.step(game.id) == "gm"
    (alarm,) = desk
    beat = [e for e in await bench.visible(game.id, None) if e.seq >= alarm.seq]
    assert [(e.kind, e.author_seat_id) for e in beat] == [("state", None), ("roll", gm.id), ("narration", gm.id)]
    # The horizon still moves past the beat's own roll and narration; the value the beat never read stays new.
    assert (await _session(bench, gm.id)).last_synced_seq == beat[-1].seq
    # The voiced figure's tail reads the value, but not the beat its GM has just played.
    assert await bench.step(game.id) == "voice"
    assert _read(voice.prompts[0]) == [(alarm.seq, "state")]
    lines = [e for e in await bench.visible(game.id, None) if e.detail.voice == "the ferryman"]
    assert [(e.kind, e.author_seat_id) for e in lines] == [("action", gm.id), ("speech", gm.id)]
    silence = await _stay_silent(bench, game.id, mara.id)
    assert await bench.step(game.id) == "gm"
    # The next beat reads the value, the voiced lines and Mara's silence once each, and none of its own roll or
    # narration.
    assert _read(script.prompts[2]) == [(alarm.seq, "state"), *[(e.seq, e.kind) for e in lines], silence]
    events = await bench.visible(game.id, None)
    assert [e.text for e in events if e.kind == "narration"] == [
        "The harbor bell rings.",
        "A lantern sways on the pier.",
        "The ferryman looks away.",
    ]
    rolls = [e for e in events if e.kind == "roll"]
    assert len(rolls) == 2 and rolls[0] == beat[1] and rolls[1].seq > lines[-1].seq
    silence = await _stay_silent(bench, game.id, mara.id)
    assert await bench.step(game.id) == "gm"
    assert _read(script.prompts[3]) == [silence]
    assert (await bench.visible(game.id, mara.id))[-1].text == "Fog rolls in."


async def test_a_retried_beat_reads_and_finds_what_its_interrupted_attempt_committed(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]
    script = Script(
        '{"beat"',
        _handoff("speak", speakers=["Mara"]),
        narration("The harbor bell rings."),
        FADED,
        TAIL,
        STOP,
        FADED,
        TAIL,
        _handoff("speak", speakers=["Mara"]),
        narration("The footprints fade into the fog."),
    )
    TestProviderControl.register_responder(Purpose.gm_turn, script)
    assert await bench.step(game.id) == "gm"
    silence = await _stay_silent(bench, game.id, mara.id)
    opened = await _session(bench, gm.id)
    with pytest.raises(DomainError) as stopped:
        await bench.step(game.id)
    assert stopped.value.code == ErrorCode.E_INTERRUPTED
    # The stopped attempt committed its calculation and its roll, but its session was never saved.
    assert await _session(bench, gm.id) == opened
    committed = [e for e in await bench.visible(game.id, None) if e.seq > silence[0]]
    assert [(e.kind, e.author_seat_id) for e in committed] == [
        ("state", gm.id),
        ("calculation", gm.id),
        ("roll", gm.id),
    ]
    assert await bench.step(game.id) == "gm"
    # The retry reads them after Mara's silence, since its conversation never recorded them, and repeating each call
    # finds what the stopped attempt committed instead of changing the state or rolling again. Its narration is
    # published once.
    assert _read(script.prompts[2]) == [silence, *[(e.seq, e.kind) for e in committed]]
    beat = [e for e in await bench.visible(game.id, None) if e.seq > silence[0]]
    assert beat[:3] == committed and [(e.kind, e.text) for e in beat[3:]] == [
        ("narration", "The footprints fade into the fog.")
    ]
    assert (await _session(bench, gm.id)).last_synced_seq == beat[-1].seq


async def test_an_ai_seat_never_reads_its_own_lines_again_after_another_writer_lands_mid_turn(bench, monkeypatch):
    game = await bench.open(bench.human_gm())
    mara = (await bench.seats(game.id))["Mara"]
    script = Script('{"scene"', "<speech>Who rang the bell?</speech>", "<speech>Who rang the bell?</speech>")
    TestProviderControl.register_responder(Purpose.seat_turn, script)
    # The human GM narrates while Mara writes her first turn, before it is published.
    first, told = _first(bench, lambda: bench.table.narrate(game.id, "The bell rings again."))
    monkeypatch.setattr(TurnTools, "write", first)
    for _ in range(2):
        async with bench.env.write():
            await bench.table.call_on(game.id, [mara.id])
        async with bench.env.read():
            await bench.turns.run(game.id, mara.id)
    (bell,) = told
    # Both turns are published, the same words included, and each hands the floor back to the GM.
    lines = [e for e in await bench.visible(game.id, None) if e.author_seat_id == mara.id]
    assert [(e.kind, e.text) for e in lines] == [("speech", "Who rang the bell?")] * 2
    assert bell.seq < lines[0].seq and await _floor(bench, game.id) == (GM,)
    # Her second turn reads the GM's narration once, and not her own line.
    assert _read(script.prompts[1]) == [(bell.seq, "narration")]
