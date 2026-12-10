"""Live drafts: the first reading beat of an AI turn's first public block, never a tag, private text or beat two."""

from __future__ import annotations

import random

from fireside.agents.loop import TextPartKey
from fireside.play.drafts import Draft, LiveDraft
from fireside.play.public_output import CHARACTER, NARRATION, BlockKind, TurnOutput
from fireside.play.reading import first_beat, reading_beats

NARRATION_TEXT = "The door gives way.\nCold air rolls up the stairs.\n\nSomething drags below.\n\nWhat do you do?"
BEAT = "<narration>" + NARRATION_TEXT + "</narration>"
REPLY = "Mara hesitates.\n<action>She lifts the lamp.\n\nShe steps in.</action>\n<speech>Who is there?</speech>"
PART = TextPartKey(0, 0)


def _stream(draft: LiveDraft, text: str, *, part: TextPartKey = PART, seed: int | None = None) -> list[Draft | None]:
    """Feed one part's cumulative text one character at a time, or in seeded random chunks."""
    rng = random.Random(seed)
    shown, end = [], 0
    while end < len(text):
        end = min(len(text), end + (1 if seed is None else rng.randint(1, 9)))
        shown.append(draft.update(part, text[:end]))
    return shown


def test_a_gm_draft_grows_through_the_first_beat_of_its_narration_and_holds_there():
    first = reading_beats(NARRATION_TEXT)[0]
    shown = _stream(LiveDraft(NARRATION), "Let me check the stairs first.\n" + BEAT)
    drafts = [d for d in shown if d is not None]
    assert {d.field for d in drafts} == {"narration"}
    assert all(first.startswith(d.text) for d in drafts)
    # Nothing shows before the narration opens, and from the first character of the next beat on it stays put.
    assert shown[: len("Let me check the stairs first.\n<narration>")] == [None] * 42
    settled = shown[len("Let me check the stairs first.\n<narration>") + NARRATION_TEXT.index("Something") :]
    assert set(settled) == {Draft("narration", first)}


def test_a_seat_draft_shows_the_first_block_without_tags_or_private_text_whatever_the_chunking():
    for seed in (None, *range(40)):
        drafts = [d for d in _stream(LiveDraft(CHARACTER), REPLY, seed=seed) if d is not None]
        assert drafts[-1] == Draft("action", "She lifts the lamp.")
        for draft in drafts:
            assert draft.field == "action" and "She lifts the lamp.".startswith(draft.text)
            assert "<" not in draft.text and ">" not in draft.text and "hesitates" not in draft.text


def test_untagged_output_never_drafts():
    assert not any(_stream(LiveDraft(CHARACTER), "I take the stairs.\n\nThen the hall."))
    assert not any(_stream(LiveDraft(NARRATION), "The passage opens ahead.\n\nCold air drifts up."))


def test_a_block_the_role_may_not_write_never_drafts():
    assert not any(_stream(LiveDraft(NARRATION), "<speech>Halt!</speech><action>He draws steel.</action>"))
    shown = _stream(LiveDraft(CHARACTER), "<narration>Night falls.</narration><speech>Let us go.</speech>")
    drafts = [d for d in shown if d is not None]
    assert all(d.field == "speech" and "Let us go.".startswith(d.text) for d in drafts)
    assert drafts[-1] == Draft("speech", "Let us go.")


def test_nothing_is_drafted_before_text_arrives_inside_a_block():
    draft = LiveDraft(CHARACTER)
    assert [draft.update(PART, text) for text in ("<spe", "<speech>", "<speech>\n ")] == [None, None, None]
    assert draft.update(PART, "<speech>\n Hi") == Draft("speech", "Hi")


def test_a_later_part_never_continues_an_earlier_block():
    draft = LiveDraft(NARRATION)
    # The model leaves its narration open and calls a tool: the part ends, and so does the block.
    assert draft.update(TextPartKey(0, 0), "<narration>The door") == Draft("narration", "The door")
    assert draft.update(TextPartKey(2, 0), " is trapped: DC 15.</narration>") == Draft("narration", "The door")
    assert draft.update(TextPartKey(2, 0), " is trapped: DC 15.</narration><narration>Cold air.") == Draft(
        "narration", "The door"
    )


def test_working_text_before_a_tool_call_never_drafts_and_the_reply_after_it_does():
    draft = LiveDraft(NARRATION)
    assert draft.update(TextPartKey(0, 0), "Let me check the rules.\n\nThen") is None
    # The reply after the tool call is a new part with the first public block of the turn.
    assert draft.update(TextPartKey(2, 0), "Done.\n<narration>The door") == Draft("narration", "The door")
    assert draft.update(TextPartKey(2, 0), "Done.\n<narration>The door opens.\n\nBeyond") == Draft(
        "narration", "The door opens."
    )


def _script(rng: random.Random, kinds: frozenset[BlockKind]) -> list[list[str]]:
    """A random turn: responses of text parts mixing private notes, public and foreign blocks and broken tags."""
    names = sorted(kinds) + ["speech" if kinds == NARRATION else "narration"]
    pieces = [
        lambda: f"note {rng.randint(0, 9)} ",
        lambda: f"<{rng.choice(names)}>Beat {rng.randint(0, 9)}.\n\nMore {rng.randint(0, 9)}.</{rng.choice(names)}>",
        lambda: f"<{rng.choice(names)}>Open {rng.randint(0, 9)}",
        lambda: f"</{rng.choice(names)}>",
        lambda: "<narr" if rng.random() < 0.5 else "<speech ",
        lambda: "\n\n",
    ]
    return [
        ["".join(rng.choice(pieces)() for _ in range(rng.randint(0, 5))) for _ in range(rng.randint(1, 3))]
        for _ in range(rng.randint(1, 4))
    ]


def test_every_draft_previews_the_first_beat_the_turn_publishes():
    """Whatever the turn writes and however it streams, a draft is a prefix of the first beat it commits."""
    previewed = 0
    for seed in range(400):
        rng = random.Random(seed)
        kinds = rng.choice([NARRATION, CHARACTER])
        script = _script(rng, kinds)
        draft, output, shown = LiveDraft(kinds), TurnOutput(kinds), []
        for stream, response in enumerate(script):
            for index, text in enumerate(response):
                shown += [d for d in _stream(draft, text, part=TextPartKey(stream, index), seed=seed) if d]
            output.add(response)
        if not output.blocks:
            assert not shown, (seed, script)
            continue
        kind, text = output.blocks[0]
        first, _ = first_beat(text, final=True)
        previewed += bool(shown)
        for preview in shown:
            assert preview.field == kind and first.startswith(preview.text), (seed, script, preview)
    # The scripts exercise drafts that settle in one part and turns whose first block comes in a later part.
    assert previewed > 100
