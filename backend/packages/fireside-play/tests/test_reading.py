"""Reading beats: prose split at blank lines into the Markdown blocks a reader takes one at a time."""

from __future__ import annotations

import pytest

from fireside_play.reading import first_beat, reading_beats

LETTER = (
    "A letter lies on the desk.\n\n"
    "> Come alone.\n>\n> Burn this.\n\n> - the harbor master\n\n"
    "The ink is fresh.\n\n"
    "- a brass key\n- a silver coin\n\n  stamped with a gull\n\n"
    "# The Chapel\n\nRain drums on the roof.\n\n---\n\n"
    "Nobody answers."
)


def test_blank_lines_separate_beats_and_single_line_breaks_stay_inside_one():
    assert reading_beats("One.\nStill one.\n\nTwo.\n \t\n\nThree.\r\n\r\nFour.") == (
        "One.\nStill one.",
        "Two.",
        "Three.",
        "Four.",
    )
    assert reading_beats("  \n\n ") == ()


def test_quotes_lists_headings_and_rules_stay_with_their_block():
    assert reading_beats(LETTER) == (
        "A letter lies on the desk.",
        "> Come alone.\n>\n> Burn this.\n\n> - the harbor master",
        "The ink is fresh.",
        # A continuation keeps its indentation, so it stays inside the list item it continues.
        "- a brass key\n- a silver coin\n\n  stamped with a gull",
        "# The Chapel\n\nRain drums on the roof.\n\n---",
        "Nobody answers.",
    )


def test_the_retired_delimiter_is_plain_prose():
    assert reading_beats("The bell tolls.\n///\nSnow falls.") == ("The bell tolls.\n///\nSnow falls.",)


def test_the_first_beat_settles_only_once_the_next_beat_begins():
    assert first_beat("") == ("", False)
    assert first_beat("The door") == ("The door", False)
    assert first_beat("The door opens.\n\n") == ("The door opens.", False)
    assert first_beat("The door opens.\n\nC") == ("The door opens.", True)
    assert first_beat("The door opens.", final=True) == ("The door opens.", True)
    # A short next line may still become a rule that joins this beat or a list that starts the next one.
    for undecided in ("-", "--", "*", "1.", "#"):
        assert first_beat(f"The door opens.\n\n{undecided}") == ("The door opens.", False)
    assert first_beat("The door opens.\n\n---\n\nNext") == ("The door opens.\n\n---", True)
    assert first_beat("The door opens.\n\n- a key") == ("The door opens.", True)
    assert first_beat("> Come alone.\n\n> Burn this.\n\nThe ink") == ("> Come alone.\n\n> Burn this.", True)


@pytest.mark.parametrize(
    "text",
    [
        LETTER,
        "# Title\n\nBody.\n\nMore.",
        "- one\n\n  continued\n\n- two\n\nAfter.",
        "1. first\n2. second\n\nThen.",
        "---\n\nOpening after a rule.\n\nNext.",
        "Short.\n\n--\n\nDashes as prose.",
    ],
)
def test_every_streamed_prefix_shows_a_prefix_of_the_finished_first_beat(text):
    finished, _ = first_beat(text, final=True)
    assert finished == reading_beats(text)[0]
    settled = False
    for end in range(1, len(text) + 1):
        shown, now_settled = first_beat(text[:end])
        assert finished.startswith(shown), (text[:end], shown)
        # Once settled, the beat never changes again.
        assert not settled or (shown, now_settled) == (finished, True)
        settled = now_settled
