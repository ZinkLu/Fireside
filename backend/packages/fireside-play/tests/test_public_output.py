"""The public output protocol: role-scoped XML blocks parsed incrementally, whatever the chunking.

Only the content of a block the role may write is public. Every case below lists the private fragments it holds, and
no view of the parser, while the text streams or once it is complete, may ever show one of them or any tag syntax.
"""

from __future__ import annotations

import random
from collections.abc import Iterator

import pytest

from fireside_play.public_output import (
    CHARACTER,
    NARRATION,
    PublicOutputParser,
    TurnOutput,
    parse_public_output,
    public_blocks,
    segments,
)

#: (kinds, text part, public blocks, private fragments that must never show)
CASES = [
    # A character's interleaved blocks keep the order it wrote them in.
    (
        CHARACTER,
        "<action>She lifts the lamp.</action>\n<speech>Who is there?</speech>\n<action>She steps back.</action>",
        [("action", "She lifts the lamp."), ("speech", "Who is there?"), ("action", "She steps back.")],
        [],
    ),
    # A block keeps its inner Markdown, blank lines between beats included.
    (CHARACTER, "<speech>Wait.\r\n\r\nListen.</speech>", [("speech", "Wait.\n\nListen.")], []),
    (
        NARRATION,
        "<narration>## The Cellar\n\n> Keep out.\n\n- a lamp\n- a rope\n\n**Cold** air *drifts* up.</narration>",
        [("narration", "## The Cellar\n\n> Keep out.\n\n- a lamp\n- a rope\n\n**Cold** air *drifts* up.")],
        [],
    ),
    # Text outside every block is private: before, between and after the blocks, and a reply with no block at all.
    (CHARACTER, "I examine the passage.", [], ["examine"]),
    (NARRATION, "Let me check the rules first.", [], ["check"]),
    (
        CHARACTER,
        "Plan: stall. <action>Shrugs.</action> Then lie. <speech>Fine.</speech> Done.",
        [("action", "Shrugs."), ("speech", "Fine.")],
        ["Plan", "stall", "lie", "Done"],
    ),
    (
        NARRATION,
        "Reading the trap rules.\n<narration>The door gives way.</narration>\nNext I hand off to Mara.",
        [("narration", "The door gives way.")],
        ["Reading", "trap", "hand off"],
    ),
    (
        NARRATION,
        "<narration>The bell tolls.</narration> The secret ledger is under the altar. <narration>Snow falls.</narration>",
        [("narration", "The bell tolls."), ("narration", "Snow falls.")],
        ["ledger", "altar"],
    ),
    # Every tag ends the open block; an opening tag begins the next one, a closing tag of either kind ends it.
    (
        CHARACTER,
        "<speech>Hi <action>waves</action> there</speech>",
        [("speech", "Hi"), ("action", "waves")],
        ["there"],
    ),
    (CHARACTER, "<speech>Hi.</action><action>Nods.</action>", [("speech", "Hi."), ("action", "Nods.")], []),
    (NARRATION, "<narration>One.<narration>Two.</narration>", [("narration", "One."), ("narration", "Two.")], []),
    # A role's other kinds of block are dropped with their content: a GM's speech, a character's narration.
    (
        NARRATION,
        "<narration>The guard bars the way.</narration><speech>Halt!</speech><action>Draws steel.</action>",
        [("narration", "The guard bars the way.")],
        ["Halt", "steel"],
    ),
    (
        NARRATION,
        "<narration>The guard says <speech>Halt!</speech> and raises his spear.</narration>",
        [("narration", "The guard says")],
        ["Halt", "spear"],
    ),
    (
        CHARACTER,
        "<narration>Night falls on the town.</narration><speech>Let us go.</speech>",
        [("speech", "Let us go.")],
        ["Night", "town"],
    ),
    # Stray closing tags and self-closing tags are dropped, and a self-closing tag ends the open block.
    (CHARACTER, "</speech>Stray.<speech>Kept.</speech></action>", [("speech", "Kept.")], ["Stray"]),
    (CHARACTER, "<speech>Run</speech> now.", [("speech", "Run")], ["now"]),
    (CHARACTER, "<speech/>Hello.<action />", [], ["Hello"]),
    (NARRATION, "<narration>Before.<narration/>After.</narration>", [("narration", "Before.")], ["After"]),
    # Case, spacing, line breaks and attributes inside a tag never reach the text.
    (CHARACTER, "< SPEECH >Loud.</ Speech >", [("speech", "Loud.")], ["SPEECH", "Speech"]),
    (CHARACTER, "<action>Lifts</action\n>", [("action", "Lifts")], []),
    (CHARACTER, '<speech to="Quinn">Over here.</speech>', [("speech", "Over here.")], ["Quinn"]),
    (NARRATION, '<NARRATION mood="grim">Rain.</Narration>', [("narration", "Rain.")], ["mood", "grim"]),
    # A tag name whose ">" never comes ends the open block and begins none: what follows it stays private.
    (CHARACTER, "<speech Hello there.</speech>", [], ["Hello"]),
    (CHARACTER, "<action>Kneels.<speech Look.", [("action", "Kneels.")], ["Look"]),
    (CHARACTER, "<action>Kneels.</action Then whispers.", [("action", "Kneels.")], ["whispers"]),
    (NARRATION, "<narration>Rain.</narration\nI should not show this.", [("narration", "Rain.")], ["should"]),
    # A block left open ends with its text part; a tag cut off by the end of the part is dropped.
    (CHARACTER, "<action>Still moving", [("action", "Still moving")], []),
    (CHARACTER, "<speech>Done.</speech><acti", [("speech", "Done.")], []),
    (CHARACTER, "<speech>Done.</spee", [("speech", "Done.")], []),
    (NARRATION, "<narration>Rain.</narration>Checking <narr", [("narration", "Rain.")], ["Checking"]),
    # Other markup and comparisons are text: public inside a block, private outside one.
    (CHARACTER, "<speechless>no tag</speechless>", [], ["no tag"]),
    (CHARACTER, "<speech>3 < 4 and <b>bold</b> > 2</speech>", [("speech", "3 < 4 and <b>bold</b> > 2")], []),
    (
        NARRATION,
        "<b>draft</b><narration>A < B, <i>quietly</i>.</narration>",
        [("narration", "A < B, <i>quietly</i>.")],
        ["draft"],
    ),
    # Empty blocks and whitespace are dropped.
    (CHARACTER, "<speech>  </speech>\n<action></action>\n", [], []),
    (NARRATION, "<narration>\n\n</narration>", [], []),
    (CHARACTER, "", [], []),
    (NARRATION, " \n\t", [], []),
]

IDS = [f"{'gm' if kinds == NARRATION else 'character'}-{index}" for index, (kinds, *_) in enumerate(CASES)]


def _chunkings(text: str) -> Iterator[list[str]]:
    """The whole text, one character at a time, every split into two and three chunks, and seeded random splits."""
    yield [text]
    yield list(text)
    for i in range(len(text) + 1):
        yield [text[:i], text[i:]]
    if len(text) <= 80:
        for i in range(len(text) + 1):
            for j in range(i, len(text) + 1):
                yield [text[:i], text[i:j], text[j:]]
    rng = random.Random(len(text))
    for _ in range(100):
        chunks, index = [], 0
        while index < len(text):
            size = rng.randint(1, 9)
            chunks.append(text[index : index + size])
            index += size
        yield chunks


@pytest.mark.parametrize(("kinds", "text", "expected", "private"), CASES, ids=IDS)
def test_every_chunking_of_a_text_part_yields_the_same_public_blocks(kinds, text, expected, private):
    assert parse_public_output(text, kinds) == tuple(expected)
    for chunks in _chunkings(text):
        parser = PublicOutputParser(kinds)
        for chunk in chunks:
            parser.feed(chunk)
        assert parser.close() == tuple(expected), chunks


@pytest.mark.parametrize(("kinds", "text", "expected", "private"), CASES, ids=IDS)
def test_no_view_ever_shows_private_text_or_tag_syntax(kinds, text, expected, private):
    """Every view while the text streams is clean, holds only public text and is a prefix of the finished blocks."""
    # Markdown may hold "<" or ">" of its own, such as a comparison or a quotation; tag syntax never.
    markup = any(mark in content for _, content in expected for mark in "<>")
    for chunks in _chunkings(text):
        parser = PublicOutputParser(kinds)
        for chunk in chunks:
            parser.feed(chunk)
            views = [content for _, content in parser.blocks]
            if (first := parser.first()) is not None:
                views.append(first[1])
            for view in views:
                assert not any(fragment in view for fragment in private), (chunks, view)
                assert not any(f"<{name}" in view.casefold() for name in ("narration", "speech", "action")), view
                assert not any(f"/{name}" in view.casefold() for name in ("narration", "speech", "action")), view
                assert markup or not any(mark in view for mark in "<>"), (chunks, view)
            view = parser.blocks
            assert len(view) <= len(expected)
            for index, (kind, content) in enumerate(view):
                assert kind == expected[index][0]
                last = index == len(view) - 1
                assert expected[index][1].startswith(content) if last else content == expected[index][1]


def test_tags_split_anywhere_by_the_stream_are_held_back_until_they_resolve():
    parser = PublicOutputParser(CHARACTER)
    parser.feed("Hmm, maybe.<ac")
    assert (parser.blocks, parser.first()) == ((), None)
    parser.feed("tion>Lifts the lamp.</acti")
    # The block's text is visible, and it has not ended while its closing tag is incomplete.
    assert parser.first() == ("action", "Lifts the lamp.", False)
    parser.feed("on> Not this.<spee")
    assert parser.first() == ("action", "Lifts the lamp.", True)
    parser.feed("ch>Who")
    parser.feed(" is there?</spee")
    parser.feed("ch> Nor this.")
    assert parser.close() == (("action", "Lifts the lamp."), ("speech", "Who is there?"))


def test_a_first_block_ends_when_its_tag_closes_or_another_tag_begins():
    parser = PublicOutputParser(NARRATION)
    parser.feed("<narration>The door")
    assert parser.first() == ("narration", "The door", False)
    parser.feed(" gives way.")
    assert parser.first() == ("narration", "The door gives way.", False)
    parser.feed("<narration>")
    assert parser.first() == ("narration", "The door gives way.", True)
    # A block of a kind the role may not write still ends the one before it, and its text never shows.
    other = PublicOutputParser(NARRATION)
    other.feed("<narration>Rain.<speech>Halt")
    assert (other.first(), other.blocks) == (("narration", "Rain.", True), (("narration", "Rain."),))


def test_a_bounded_fragment_is_held_back_and_a_long_one_is_dropped():
    parser = PublicOutputParser(CHARACTER)
    parser.feed("<speech>Hello.</speech><speech Hello there, ")
    assert parser.blocks == (("speech", "Hello."),)
    parser.feed("x" * 120)
    # Past the bound no ">" can make a tag of it: it opens nothing, so the text after it stays private.
    parser.feed("> And more.")
    assert parser.close() == (("speech", "Hello."),)


def test_a_closed_part_reads_no_more_and_an_abandoned_one_shows_only_clean_text():
    parser = PublicOutputParser(CHARACTER)
    parser.feed("Thinking aloud.<speech>Half a thought</spe")
    # A cancelled turn never closes the parser; what it shows is already free of tags and private text.
    assert parser.blocks == (("speech", "Half a thought"),)
    assert parser.close() == (("speech", "Half a thought"),)
    assert parser.close() == (("speech", "Half a thought"),)
    with pytest.raises(RuntimeError):
        parser.feed("more")


def test_each_text_part_is_read_on_its_own():
    # The first part leaves its block open before a tool call; the next part's working text never continues it.
    parts = ["Let me look.<narration>The door gives way.", "The trap needs a DC 15 check.</narration>"]
    assert public_blocks(parts, NARRATION) == (("narration", "The door gives way."),)
    assert public_blocks(["<speech>Wait.", "<action>Waves.</action>"], CHARACTER) == (
        ("speech", "Wait."),
        ("action", "Waves."),
    )


def test_a_turn_gathers_every_response_in_order_and_publishes_a_repeated_block_once():
    turn = TurnOutput(NARRATION)
    turn.add(["Let me check the rules first."])
    turn.add(["<narration>The door gives way.</narration>", "Now the handoff."])
    assert turn.blocks == (("narration", "The door gives way."),)
    # After the harness asked it to finish, the model restates its block word for word and adds a new one.
    turn.add(["<narration>The door gives way.</narration>\n<narration>Cold air rolls up.</narration>"])
    assert turn.blocks == (("narration", "The door gives way."), ("narration", "Cold air rolls up."))
    # A response may repeat a beat of its own on purpose; only a block an earlier response holds is dropped.
    seat = TurnOutput(CHARACTER)
    seat.add(["<speech>No.</speech><action>Turns away.</action><speech>No.</speech>"])
    seat.add(["<speech>No.</speech><action>Leaves.</action>"])
    assert seat.blocks == (("speech", "No."), ("action", "Turns away."), ("speech", "No."), ("action", "Leaves."))
    assert segments(seat.blocks) == seat.blocks
    assert segments((("narration", "Rain."), ("speech", "Hi."))) == (("speech", "Hi."),)


def test_consecutive_identical_text_parts_in_one_response_are_published_once():
    # Some streaming providers replay the same TextPart twice inside one ModelResponse; collapse consecutive duplicates
    # without touching intentional repetition within a single TextPart.
    seat = TurnOutput(CHARACTER)
    line = "<action>She lowers her staff.</action>\n<speech>Stay behind me.</speech>"
    seat.add([line, line])
    assert seat.blocks == (("action", "She lowers her staff."), ("speech", "Stay behind me."))
    # Distinct parts inside the same response, or deliberate repetition inside one part, stay intact.
    seat_again = TurnOutput(CHARACTER)
    seat_again.add(["<speech>Wait.</speech><speech>Wait.</speech>", "<action>Listens.</action>"])
    assert seat_again.blocks == (("speech", "Wait."), ("speech", "Wait."), ("action", "Listens."))


def test_only_adjacent_parts_with_the_same_complete_public_reply_collapse():
    seat = TurnOutput(CHARACTER)
    line = "<action>Steps aside.</action><speech>After you.</speech>"
    changed = "<action>Steps aside.</action><speech>After you!</speech>"
    seat.add([line + " Private note.", "Thinking. " + line, changed, line])
    pair = (("action", "Steps aside."), ("speech", "After you."))
    assert seat.blocks == (*pair, ("action", "Steps aside."), ("speech", "After you!"), *pair)
