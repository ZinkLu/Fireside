"""Only what an AI role writes inside its public tags reaches the table, across every request of its turn.

Each scripted step answers one model request: a string is a text response, and a tool call may carry the text the
model writes before it (`text`), as models do when they explain what they are about to look up. Every reply mixes the
model's working text with its tagged output, so each test checks that none of the working text reaches a live draft,
an event, a replay or the transcript, while every public block is published once and in order.
"""

from __future__ import annotations

import json

import pytest
from fireside_kernel.errors import DomainError, ErrorCode, ProviderError
from pydantic import BaseModel
from pydantic_ai.messages import (
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    RetryFeedbackPart,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    UserPromptPart,
)
from pydantic_ai.models.function import DeltaThinkingPart, DeltaToolCall, FunctionModel

from fireside_llm._pai import MeteredModel
from fireside_llm.testing import TestProviderControl
from fireside_models.llm import CallContext, Purpose
from fireside_models.play import GmAction, SpeakAction, VoiceAction
from fireside_play.reading import reading_beats
from fireside_play.service.replays import ReplayService
from tests.support.public_output import narration

FERRYMAN = VoiceAction(name="the ferryman")


def _handoff(*speakers: str, text: str = "") -> dict:
    call: dict = {"tool_name": "handoff", "arguments": {"kind": "speak", "speakers": list(speakers)}}
    return {"text": text, **call} if text else call


def _script(purpose: Purpose, *steps: object) -> list[str]:
    """Answer each request of this purpose with the next step; returns the last message of every request."""
    queue, seen = list(steps), []

    def respond(messages, seed):
        seen.append(messages[-1].content)
        step = queue.pop(0)
        if isinstance(step, Exception):
            raise step
        return step if isinstance(step, str) else json.dumps(step)

    TestProviderControl.register_responder(purpose, respond)
    return seen


async def _leaks(bench, game_id, fragments: tuple[str, ...], drafts: list[tuple]) -> list[str]:
    """Every place a private fragment or a protocol tag shows up: drafts, events, replays and the transcript."""
    replays = await bench.env.load(ReplayService)
    seats = await bench.seats(game_id)
    async with bench.env.read():
        records = [await replays.export(game_id, view="public")]
        for seat in seats.values():
            if seat.role != "gm":
                records.append(await replays.export(game_id, view="seat", seat_id=seat.id))
    places = {
        "drafts": json.dumps([draft[2] for draft in drafts], ensure_ascii=False),
        "events": json.dumps([e.text for e in await bench.visible(game_id, None)], ensure_ascii=False),
        "replays": json.dumps(records, ensure_ascii=False),
        "transcript": ReplayService.markdown(records[0]),
    }
    marks = (*fragments, "<narration", "</narration", "<speech", "</speech", "<action", "</action")
    return [f"{mark!r} in {place}" for place, text in places.items() for mark in marks if mark in text]


async def _floor(bench, game_id):
    async with bench.env.read():
        return (await bench.games.game(game_id)).floor_queue


async def _gm_session(bench, seat_id):
    async with bench.env.read() as repos:
        return await repos.conversation_windows.get(seat_id)


def _responses(bench, monkeypatch, *responses: ModelResponse):
    """Replay native responses through the metered loop, including empty and thinking-only endings."""
    queue, requests = list(responses), []

    def respond(messages, info):
        requests.append(list(messages))
        assert queue, "The loop made an unexpected extra model request."
        return queue.pop(0)

    async def stream(messages, info):
        response = respond(messages, info)
        # FunctionModel requires one stream item even when the response has no parts.
        yield {}
        for index, part in enumerate(response.parts):
            if isinstance(part, TextPart):
                yield part.content
            elif isinstance(part, ThinkingPart):
                yield {index: DeltaThinkingPart(content=part.content)}
            elif isinstance(part, ToolCallPart):
                yield {index: DeltaToolCall(name=part.tool_name, json_args=part.args_as_json_str())}
            else:
                raise AssertionError(f"Unsupported scripted part: {part}")

    model = MeteredModel(FunctionModel(respond, stream_function=stream))
    monkeypatch.setattr(bench.turns.agent_host.gateway.models, "model", lambda spec: model)
    return requests


@pytest.fixture(
    params=[[], [TextPart("")], [ThinkingPart("The beat is complete.")]], ids=["empty", "blank", "thinking"]
)
def empty_final(request):
    return ModelResponse(parts=request.param)


# ---------------------------------------------------------------- the GM's beat


@pytest.mark.parametrize("streamed", [False, True], ids=["buffered", "streamed"])
@pytest.mark.parametrize("retried", [False, True], ids=["direct-handoff", "handoff-on-retry"])
async def test_an_empty_final_after_narration_and_handoff_keeps_the_beat(
    bench, monkeypatch, empty_final, streamed, retried
):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]
    line = "The bell tolls over the harbor."
    text = TextPart(narration(line))
    handoff = ToolCallPart("handoff", {"kind": "speak", "speakers": ["Mara"]})
    steps = (
        [ModelResponse(parts=[text]), ModelResponse(parts=[handoff])]
        if retried
        else [ModelResponse(parts=[text, handoff])]
    )
    requests = _responses(bench, monkeypatch, *steps, empty_final)
    drafts: list[tuple] = []
    await bench.turns.run(game.id, gm.id, on_draft=(lambda *draft: drafts.append(draft)) if streamed else None)
    session = await _gm_session(bench, gm.id)
    assert len(requests) == len(steps) + 1
    retries = [
        part
        for message in ModelMessagesTypeAdapter.validate_json(session.messages_json)
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, RetryFeedbackPart)
    ]
    assert len(retries) == int(retried)
    if retried:
        assert "Call handoff once" in retries[0].content
    assert [e.text for e in await bench.visible(game.id, None) if e.kind == "narration"] == [line]
    assert await _floor(bench, game.id) == (SpeakAction(seat_id=mara.id), GmAction())
    assert await _gm_session(bench, gm.id) == session
    if streamed:
        assert drafts[-1][2] == line
    assert await _leaks(bench, game.id, ("The beat is complete.",), drafts) == []


@pytest.mark.parametrize("streamed", [False, True], ids=["buffered", "streamed"])
@pytest.mark.parametrize("recovers", [False, True], ids=["still-empty", "completed-on-retry"])
async def test_an_empty_final_without_narration_or_handoff_still_requires_completion(
    bench, monkeypatch, empty_final, streamed, recovers
):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]
    before = await _floor(bench, game.id)
    line = "The bell tolls over the harbor."
    steps = [empty_final]
    if recovers:
        steps.append(
            ModelResponse(
                parts=[TextPart(narration(line)), ToolCallPart("handoff", {"kind": "speak", "speakers": ["Mara"]})]
            )
        )
    steps.append(empty_final)
    requests = _responses(bench, monkeypatch, *steps)
    drafts: list[tuple] = []
    on_draft = (lambda *draft: drafts.append(draft)) if streamed else None
    if recovers:
        await bench.turns.run(game.id, gm.id, on_draft=on_draft)
        assert [e.text for e in await bench.visible(game.id, None) if e.kind == "narration"] == [line]
        assert await _floor(bench, game.id) == (SpeakAction(seat_id=mara.id), GmAction())
    else:
        with pytest.raises(ProviderError) as error:
            await bench.turns.run(game.id, gm.id, on_draft=on_draft)
        assert error.value.code == ErrorCode.E_MODEL_OUTPUT_INVALID
        assert [e for e in await bench.visible(game.id, None) if e.kind == "narration"] == []
        assert drafts == [] and await _floor(bench, game.id) == before
        assert await _gm_session(bench, gm.id) is None
    assert len(requests) == len(steps)
    retry = requests[1][-1].parts[0]
    assert isinstance(retry, UserPromptPart) and "Call handoff once" in retry.content


@pytest.mark.parametrize("structured", [False, True], ids=["unchecked-text", "structured"])
async def test_empty_output_still_fails_without_a_completion_check_or_a_valid_structure(
    bench, monkeypatch, empty_final, structured
):
    class Answer(BaseModel):
        answer: str

    async def complete():
        return None

    requests = _responses(bench, monkeypatch, empty_final, empty_final)
    instance = await bench.turns.agent_host.instance("gm", "gm_turn")
    with pytest.raises(ProviderError) as error:
        await instance.run(
            prompt="Answer the question.",
            instructions="Provide an answer.",
            output_type=Answer if structured else str,
            ctx=CallContext(),
            completion_check=complete if structured else None,
        )
    assert error.value.code == ErrorCode.E_MODEL_OUTPUT_INVALID
    assert len(requests) == 2


async def test_a_gm_beat_publishes_the_narration_of_every_request_once_in_order_and_nothing_else(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]
    private = ("Let me check the rules", "Mara has not spoken yet", "Now the floor goes to Mara", "one more line")
    _script(
        Purpose.gm_turn,
        # Working text before a lookup, then a narration block written beside the handoff and its own remarks, then a
        # last block in the final answer: three requests, two of them with tool calls.
        {"text": "Let me check the rules before I narrate.", "tool_name": "read_doc", "arguments": {"ref": "Mara"}},
        _handoff(
            "Mara",
            text=(
                "Mara has not spoken yet.\n<narration>The lamps gutter as the tide turns.\n\n"
                "Salt crusts the rail.</narration>\nNow the floor goes to Mara."
            ),
        ),
        f"Mara's turn is set; one more line.\n{narration('A gull cries over the water.')}",
    )
    drafts: list[tuple] = []
    await bench.turns.run(game.id, gm.id, on_draft=lambda *draft: drafts.append(draft))
    (told,) = [e for e in await bench.visible(game.id, None) if e.kind == "narration"]
    assert told.text == "The lamps gutter as the tide turns.\n\nSalt crusts the rail.\n\nA gull cries over the water."
    assert told.author_seat_id == gm.id and told.detail.beats == ()
    # The draft previews the first reading beat of the first block, whichever request wrote it, and the committed
    # narration starts with exactly that beat, so the reader picks it up where the draft stopped.
    first = reading_beats(told.text)[0]
    assert drafts and {(seat, field, vis.kind) for seat, field, _, vis in drafts} == {(gm.id, "narration", "scene")}
    assert all(first.startswith(text) for _, _, text, _ in drafts) and drafts[-1][2] == first
    assert await _floor(bench, game.id) == (SpeakAction(seat_id=mara.id), GmAction())
    assert await _leaks(bench, game.id, private, drafts) == []


async def test_a_block_repeated_after_the_completion_check_is_published_once(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    requests = _script(
        Purpose.gm_turn,
        narration("The bell tolls."),
        _handoff("Mara", text="I forgot to hand over the floor."),
        "<narration>The bell tolls.</narration>\n<narration>Mara looks up at the tower.</narration>",
    )
    drafts: list[tuple] = []
    await bench.turns.run(game.id, seats["GM"].id, on_draft=lambda *draft: drafts.append(draft))
    # The check asked for the handoff and said the block already written stands; the model wrote it again anyway, and
    # the repeat of an earlier request's block is dropped while the new block follows it.
    assert "Call handoff once" in requests[1] and "never repeat one" in requests[1]
    narrated = [e.text for e in await bench.visible(game.id, None) if e.kind == "narration"]
    assert narrated == ["The bell tolls.\n\nMara looks up at the tower."]
    assert drafts[-1][2] == "The bell tolls."
    assert await _leaks(bench, game.id, ("forgot to hand over",), drafts) == []


@pytest.mark.parametrize("recovers", [True, False], ids=["tagged-on-retry", "never-tagged"])
async def test_an_untagged_gm_beat_is_asked_for_its_narration_and_never_publishes_the_raw_text(bench, recovers):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]
    before = await _floor(bench, game.id)
    line = "The bell tolls over the harbor."
    requests = _script(
        Purpose.gm_turn,
        _handoff("Mara", text="Mara should speak next."),
        line,
        narration(line) if recovers else line,
    )
    drafts: list[tuple] = []
    if recovers:
        await bench.turns.run(game.id, gm.id, on_draft=lambda *draft: drafts.append(draft))
    else:
        with pytest.raises(ProviderError):
            await bench.turns.run(game.id, gm.id, on_draft=lambda *draft: drafts.append(draft))
    # The untagged answer was private: the completion check said nothing was public yet and asked for the block.
    assert "Your reply has no public narration yet" in requests[2]
    narrated = [e.text for e in await bench.visible(game.id, None) if e.kind == "narration"]
    if recovers:
        assert narrated == [line] and [d[2] for d in drafts][-1] == line
        assert await _floor(bench, game.id) == (SpeakAction(seat_id=mara.id), GmAction())
    else:
        # Nothing reaches the table, not even the raw response: no draft, no narration, and the floor stays as it
        # was, because a handoff takes effect only with its beat's narration.
        assert (narrated, drafts) == ([], [])
        assert await _floor(bench, game.id) == before
        assert await _gm_session(bench, gm.id) is None
    assert await _leaks(bench, game.id, ("Mara should speak next",), drafts) == []


async def test_a_beat_that_fails_after_writing_a_block_publishes_nothing(bench):
    game = await bench.open(bench.me())
    gm = (await bench.seats(game.id))["GM"]
    before = await _floor(bench, game.id)
    _script(
        Purpose.gm_turn,
        {"text": "<narration>The bridge sways.</narration>", "tool_name": "read_doc", "arguments": {"ref": "Mara"}},
        DomainError(ErrorCode.E_INTERRUPTED, "The server stopped mid-beat."),
    )
    drafts: list[tuple] = []
    with pytest.raises(DomainError):
        await bench.turns.run(game.id, gm.id, on_draft=lambda *draft: drafts.append(draft))
    # The block was previewed while it streamed, but only a completed beat commits: the draft is all there was.
    assert drafts[-1][2] == "The bridge sways."
    assert [e for e in await bench.visible(game.id, None) if e.kind == "narration"] == []
    assert await _floor(bench, game.id) == before and await _gm_session(bench, gm.id) is None


# ---------------------------------------------------------------- AI seats and voiced lines


async def test_an_ai_seat_publishes_the_blocks_of_every_request_in_order_and_drops_foreign_ones(bench):
    game = await bench.open()
    seats = await bench.seats(game.id)
    mara = seats["Mara"]
    assert await bench.step(game.id) == "gm"
    private = ("Noting the bell first", "Time to move", "That should do", "The fog parts")
    _script(
        Purpose.seat_turn,
        {
            "text": "Noting the bell first.\n<action>Mara glances at the bell tower.</action>",
            "tool_name": "write_note",
            "arguments": {"markdown": "The bell rang twice."},
        },
        "Time to move.\n<action>Mara lifts the lantern.</action>\n<narration>The fog parts.</narration>\n"
        "<speech>Over there.</speech>\nThat should do.",
    )
    drafts: list[tuple] = []
    await bench.turns.run(game.id, mara.id, on_draft=lambda *draft: drafts.append(draft))
    events = [e for e in await bench.visible(game.id, None) if e.author_seat_id == mara.id and e.kind != "note"]
    # The block written before the notebook call comes first; a seat's narration block is not its to publish.
    assert [(e.kind, e.text) for e in events] == [
        ("action", "Mara glances at the bell tower."),
        ("action", "Mara lifts the lantern."),
        ("speech", "Over there."),
    ]
    assert {(seat, field) for seat, field, _, _ in drafts} == {(mara.id, "action")}
    assert all("Mara glances at the bell tower.".startswith(d[2]) for d in drafts)
    assert drafts[-1][2] == "Mara glances at the bell tower."
    assert (await bench.seats(game.id))["Mara"].note == "The bell rang twice."
    assert await _leaks(bench, game.id, private, drafts) == []


async def test_a_seated_npc_publishes_only_its_tagged_blocks_to_the_scene(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, mara, oren = seats["GM"], seats["Mara"], seats["Oren"]
    async with bench.env.write():
        await bench.table.set_scene(game.id, members=[mara.id, oren.id])
        await bench.table.queue_speakers(game.id, [SpeakAction(seat_id=oren.id)])
    _script(
        Purpose.seat_turn,
        "Oren hides the ledger; he must not mention it.\n<action>Oren wipes the counter.</action>\n"
        "<speech>We're closed.\n\nCome back at dawn.</speech>\nKeep the ledger secret.",
    )
    drafts: list[tuple] = []
    await bench.turns.run(game.id, oren.id, on_draft=lambda *draft: drafts.append(draft))
    events = [e for e in await bench.visible(game.id, None) if e.author_seat_id == oren.id]
    assert [(e.kind, e.text) for e in events] == [
        ("action", "Oren wipes the counter."),
        ("speech", "We're closed.\n\nCome back at dawn."),
    ]
    # On scene, the NPC's draft and its events reach the scene, and the player sees both blocks.
    assert {(seat, field, vis.kind) for seat, field, _, vis in drafts} == {(oren.id, "action", "scene")}
    assert {e.id for e in events} <= {e.id for e in await bench.visible(game.id, mara.id)}
    assert gm.id in events[0].visibility.seat_ids
    assert await _leaks(bench, game.id, ("ledger",), drafts) == []


async def test_a_voiced_line_publishes_only_its_tagged_blocks_under_the_figure(bench):
    game = await bench.open(bench.me())
    seats = await bench.seats(game.id)
    gm, mara = seats["GM"], seats["Mara"]
    async with bench.env.write():
        await bench.table.queue_speakers(game.id, [FERRYMAN, SpeakAction(seat_id=mara.id)])
    _script(
        Purpose.gm_voice,
        "Keep him curt.\n<narration>The lamp swings.</narration>\n<speech>Fare's a copper.</speech>\n"
        "<action>Holds out a palm.</action>\nThat covers it.",
    )
    drafts: list[tuple] = []
    await bench.turns.voice(game.id, on_draft=lambda *draft: drafts.append(draft))
    lines = [e for e in await bench.visible(game.id, None) if e.detail.voice]
    assert [(e.kind, e.text, e.author_seat_id, e.detail.voice) for e in lines] == [
        ("speech", "Fare's a copper.", gm.id, "the ferryman"),
        ("action", "Holds out a palm.", gm.id, "the ferryman"),
    ]
    # The draft names the figure, so the table labels it before the line commits.
    assert drafts and {(seat, field, voice) for seat, field, _, _, voice in drafts} == {(gm.id, "speech", FERRYMAN)}
    assert all("Fare's a copper.".startswith(d[2]) for d in drafts) and drafts[-1][2] == "Fare's a copper."
    assert await _leaks(bench, game.id, ("Keep him curt", "That covers it", "The lamp swings"), drafts) == []
