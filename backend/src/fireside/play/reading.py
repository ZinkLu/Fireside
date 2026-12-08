"""Reading beats: the blank-line-separated Markdown blocks a reader takes one at a time.

Beats are presentation only. They never move the floor, change what is stored or decide who sees it: events keep their
prose as plain Markdown, the story feed splits it into beats when it plays it back, and the server uses the first beat
only to cap a live draft. Both sides group blocks the same way (`readingBeats` in the frontend's `storyPlayback.ts`
mirrors this module): a blockquote or a list stays one beat across the blank lines inside it, a heading leads into the
block after it, a horizontal rule stays with the block before it, and every other paragraph is a beat of its own.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Literal

BlockKind = Literal["prose", "quote", "list", "indented", "heading", "rule"]

#: One or more blank lines; a line holding only spaces or tabs is blank.
_BLANK_LINES = re.compile(r"\n(?:[ \t]*\n)+")
_QUOTE = re.compile(r"[ \t]*>")
_LIST = re.compile(r"[ \t]*(?:[-*+]|[0-9]+[.)]) ")
_RULE = re.compile(r"[ \t]*(?:-{3,}|\*{3,}|_{3,})[ \t]*")
_HEADING = re.compile(r"#{1,6}[ \t]")
#: Unfinished first lines that more characters can still turn into a list item, a rule or a heading.
_UNDECIDED = re.compile(r"(?:-+|\*+|_+|\+)[ \t]*|[0-9]+[.)]?|#{1,6}")


def _chunks(text: str) -> list[str]:
    normalized = text.replace("\r\n", "\n").strip()
    return [chunk for chunk in _BLANK_LINES.split(normalized) if chunk.strip()] if normalized else []


def _classify(chunk: str, *, complete: bool) -> BlockKind | None:
    """The kind of block a chunk opens, read from its first line; None while more text could still change it."""
    line = chunk.partition("\n")[0]
    rest = line.lstrip(" \t")
    if _QUOTE.match(line):
        return "quote"
    if _LIST.match(line):
        return "list"
    if not (complete or "\n" in chunk) and (not rest or _UNDECIDED.fullmatch(rest)):
        return None
    if _RULE.fullmatch(line):
        return "rule"
    if _HEADING.match(line):
        return "heading"
    return "indented" if line.startswith(("  ", "\t")) else "prose"


def _joins(kinds: Sequence[BlockKind], kind: BlockKind) -> bool:
    """Whether a block continues the beat whose blocks so far have these kinds."""
    body = next((k for k in kinds if k not in ("heading", "rule")), None)
    if body is None or kind == "rule":
        # A heading or a rule leads into the next block, and a rule closes the block before it.
        return True
    if body == "quote":
        return kind == "quote"
    if body == "list":
        return kind in ("list", "indented")
    return False


def _beats(text: str, *, final: bool, limit: int = 0) -> tuple[list[str], bool]:
    """Group the blocks of `text` into beats, at most `limit` of them when it is set.

    The flag tells whether the last beat returned is settled: a later block began a beat of its own, or the text is
    final. While the last block is still too short to classify, the beat before it holds where it is.
    """
    beats: list[str] = []
    group: list[str] = []
    kinds: list[BlockKind] = []
    chunks = _chunks(text)
    for index, chunk in enumerate(chunks):
        kind = _classify(chunk, complete=final or index < len(chunks) - 1)
        if kind is None:
            if not group:
                # The opening block belongs to the first beat whatever it turns out to be.
                group.append(chunk.strip())
            beats.append("\n\n".join(group))
            return beats, False
        if group and not _joins(kinds, kind):
            beats.append("\n\n".join(group))
            if len(beats) == limit:
                return beats, True
            group.clear()
            kinds.clear()
        # A beat starts flush; a block joining it keeps its indentation, which nests it in the list it continues.
        group.append(chunk.rstrip() if group else chunk.strip())
        kinds.append(kind)
    if group:
        beats.append("\n\n".join(group))
    return beats, final


def reading_beats(text: str) -> tuple[str, ...]:
    """Split finished Markdown prose into its reading beats."""
    return tuple(_beats(text, final=True)[0])


def first_beat(text: str, *, final: bool = False) -> tuple[str, bool]:
    """The first reading beat of prose that may still be arriving, and whether it is settled.

    A settled beat can no longer grow: a later block has begun the next beat, or the text is final. Every unsettled
    result is a prefix of the beat the finished text starts with.
    """
    beats, settled = _beats(text, final=final, limit=1)
    return (beats[0], settled) if beats else ("", final)


__all__ = ["BlockKind", "first_beat", "reading_beats"]
