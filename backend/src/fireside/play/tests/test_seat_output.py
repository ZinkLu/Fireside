"""The AI seat reply protocol: speech and action blocks parsed incrementally, whatever the chunking."""

from __future__ import annotations

import random
from collections.abc import Iterator

import pytest

from fireside.play.seat_output import SeatOutputParser, parse_seat_output

CASES = [
    # Interleaved blocks keep the order the seat wrote them in.
    (
        "<action>She lifts the lamp.</action>\n<speech>Who is there?</speech>\n<action>She steps back.</action>",
        [("action", "She lifts the lamp."), ("speech", "Who is there?"), ("action", "She steps back.")],
    ),
    # A block keeps its inner Markdown, blank lines between beats included.
    ("<speech>Wait.\r\n\r\nListen.</speech>", [("speech", "Wait.\n\nListen.")]),
    # Untagged text is speech, before, between and after the blocks.
    ("I examine the passage.", [("speech", "I examine the passage.")]),
    ("Hmm. <action>Shrugs.</action> Fine.", [("speech", "Hmm."), ("action", "Shrugs."), ("speech", "Fine.")]),
    # An opening tag ends the block before it; a closing tag ends the open block whichever kind it names.
    ("<speech>Hi <action>waves</action> there</speech>", [("speech", "Hi"), ("action", "waves"), ("speech", "there")]),
    ("<speech>Hi.</action><action>Nods.</action>", [("speech", "Hi."), ("action", "Nods.")]),
    # Stray closing tags and self-closing tags are dropped.
    ("</speech>Stray.<speech>Kept.</speech></action>", [("speech", "Stray."), ("speech", "Kept.")]),
    ("Run</speech> now.", [("speech", "Run now.")]),
    ("<speech/>Hello.<action />", [("speech", "Hello.")]),
    # Case, spacing, line breaks and attributes inside a tag never reach the text.
    ("< SPEECH >Loud.</ Speech >", [("speech", "Loud.")]),
    ("<action>Lifts</action\n>", [("action", "Lifts")]),
    ('<speech to="Quinn">Over here.</speech>', [("speech", "Over here.")]),
    # A tag name whose ">" never comes still opens or closes its block.
    ("<speech Hello there.</speech>", [("speech", "Hello there.")]),
    ("<action Kneels.\n<speech>Look.", [("action", "Kneels."), ("speech", "Look.")]),
    # Unclosed blocks end with the reply; a tag cut off by the end is dropped.
    ("<action>Still moving", [("action", "Still moving")]),
    ("<speech>Done.</speech><acti", [("speech", "Done.")]),
    ("<speech>Done.</spee", [("speech", "Done.")]),
    # Other markup and comparisons are text.
    ("<speechless>no tag</speechless>", [("speech", "<speechless>no tag</speechless>")]),
    ("<speech>3 < 4 and <b>bold</b> > 2</speech>", [("speech", "3 < 4 and <b>bold</b> > 2")]),
    # Empty blocks and whitespace are dropped.
    ("<speech>  </speech>\n<action></action>\n", []),
    ("", []),
    (" \n\t", []),
]


def _chunkings(text: str) -> Iterator[list[str]]:
    """Every split into two and three chunks, one character at a time and seeded random splits."""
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


@pytest.mark.parametrize(("reply", "expected"), CASES)
def test_every_chunking_of_a_reply_yields_the_same_blocks(reply, expected):
    assert parse_seat_output(reply) == tuple(expected)
    for chunks in _chunkings(reply):
        parser = SeatOutputParser()
        for chunk in chunks:
            parser.feed(chunk)
        assert parser.close() == tuple(expected), chunks


@pytest.mark.parametrize(("reply", "expected"), [c for c in CASES if "<" not in "".join(t for _, t in c[1])])
def test_partial_views_show_no_tag_syntax_and_only_grow(reply, expected):
    """Every view while the reply streams is clean and a prefix of the blocks the finished reply has."""
    for chunks in _chunkings(reply):
        parser = SeatOutputParser()
        for chunk in chunks:
            parser.feed(chunk)
            view = parser.segments
            assert not any(mark in text for _, text in view for mark in "<>"), (chunks, view)
            assert len(view) <= len(expected)
            for index, (kind, text) in enumerate(view):
                assert kind == expected[index][0]
                last = index == len(view) - 1
                assert expected[index][1].startswith(text) if last else text == expected[index][1]


def test_tags_split_anywhere_by_the_stream_are_held_back_until_they_resolve():
    parser = SeatOutputParser()
    parser.feed("<ac")
    assert (parser.segments, parser.first()) == ((), None)
    parser.feed("tion>Lifts the lamp.</acti")
    # The block's text is visible, and it has not ended while its closing tag is incomplete.
    assert parser.first() == ("action", "Lifts the lamp.", False)
    parser.feed("on><spee")
    assert parser.first() == ("action", "Lifts the lamp.", True)
    parser.feed("ch>Who")
    parser.feed(" is there?</spee")
    parser.feed("ch>")
    assert parser.close() == (("action", "Lifts the lamp."), ("speech", "Who is there?"))


def test_the_first_block_ends_when_its_tag_closes_or_another_block_begins():
    parser = SeatOutputParser()
    parser.feed("Untagged words")
    assert parser.first() == ("speech", "Untagged words", False)
    parser.feed("</speech> run on")
    assert parser.first() == ("speech", "Untagged words run on", False)
    parser.feed("<action>")
    assert parser.first() == ("speech", "Untagged words run on", True)


def test_a_bounded_fragment_is_held_back_and_a_long_one_is_text():
    parser = SeatOutputParser()
    parser.feed("<speech Hello there, ")
    assert parser.segments == ()
    parser.feed("x" * 32)
    # Past the bound no ">" can make a tag of it: the name opens the block and the rest is text.
    assert parser.segments == (("speech", "Hello there, " + "x" * 32),)


def test_a_closed_reply_reads_no_more_and_an_abandoned_one_shows_only_clean_text():
    parser = SeatOutputParser()
    parser.feed("<speech>Half a thought</spe")
    # A cancelled turn never closes the parser; what it shows is already free of tags.
    assert parser.segments == (("speech", "Half a thought"),)
    assert parser.close() == (("speech", "Half a thought"),)
    assert parser.close() == (("speech", "Half a thought"),)
    with pytest.raises(RuntimeError):
        parser.feed("more")
