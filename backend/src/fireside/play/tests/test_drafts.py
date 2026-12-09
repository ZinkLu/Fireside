"""Live drafts: the first reading beat of an AI turn while the model writes it, never a tag and never beat two."""

from __future__ import annotations

import random

from fireside.play.drafts import Draft, LiveDraft
from fireside.play.reading import reading_beats

NARRATION = "The door gives way.\nCold air rolls up the stairs.\n\nSomething drags below.\n\nWhat do you do?"
REPLY = "<action>She lifts the lamp.\n\nShe steps in.</action>\n<speech>Who is there?</speech>"


def _stream(draft: LiveDraft, text: str, seed: int | None = None) -> list[Draft | None]:
    """Feed the cumulative text one character at a time, or in seeded random chunks."""
    rng = random.Random(seed)
    shown, end = [], 0
    while end < len(text):
        end = min(len(text), end + (1 if seed is None else rng.randint(1, 9)))
        shown.append(draft.update(text[:end]))
    return shown


def test_a_gm_draft_grows_through_the_first_beat_and_holds_there():
    first = reading_beats(NARRATION)[0]
    shown = _stream(LiveDraft(seat=False), NARRATION)
    drafts = [d for d in shown if d is not None]
    assert {d.field for d in drafts} == {"narration"}
    assert all(first.startswith(d.text) for d in drafts)
    # From the first character of the next beat on, the draft stays the finished first beat.
    settled = shown[NARRATION.index("Something") :]
    assert set(settled) == {Draft("narration", first)}


def test_a_seat_draft_shows_the_first_block_without_tags_whatever_the_chunking():
    for seed in (None, *range(40)):
        drafts = [d for d in _stream(LiveDraft(seat=True), REPLY, seed) if d is not None]
        assert drafts[-1] == Draft("action", "She lifts the lamp.")
        for draft in drafts:
            assert draft.field == "action" and "She lifts the lamp.".startswith(draft.text)
            assert "<" not in draft.text and ">" not in draft.text


def test_an_untagged_seat_reply_drafts_as_speech():
    drafts = [d for d in _stream(LiveDraft(seat=True), "I take the stairs.\n\nThen the hall.") if d]
    assert drafts[-1] == Draft("speech", "I take the stairs.")


def test_nothing_is_drafted_before_text_arrives():
    draft = LiveDraft(seat=True)
    assert [draft.update(text) for text in ("<spe", "<speech>", "<speech>\n ")] == [None, None, None]
    assert draft.update("<speech>\n Hi") == Draft("speech", "Hi")


def test_a_new_text_part_starts_the_draft_over():
    draft = LiveDraft(seat=False)
    assert draft.update("Let me check the rules.\n\nThen") == Draft("narration", "Let me check the rules.")
    # The model wrote a note before a tool call; its reply is a new part with its own first beat.
    assert draft.update("The door") == Draft("narration", "The door")
