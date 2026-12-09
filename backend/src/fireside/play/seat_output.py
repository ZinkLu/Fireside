"""Read an AI seat's reply: ordered speech and action blocks marked with lightweight tags, parsed as they stream.

An AI seat answers in text marked with `<speech>...</speech>` for what its character says and `<action>...</action>`
for what it does, interleaved in the order things happen. The tags are internal to the server: no draft, event or
replay ever shows one. The parser takes the reply chunk by chunk and holds back only a trailing fragment that may
still grow into a tag, so every view of it is already clean, its blocks only ever grow, and any split of the same
reply into chunks yields the same blocks.

Model formatting is recovered as follows:

- Text outside any block is speech.
- An opening tag ends whatever block came before it, so a block whose closing tag is missing ends where the next one
  begins, and the last block ends with the reply.
- A closing tag ends the open block whichever kind it names; with no block open it is stray and dropped.
- Whatever a tag holds between its name and its ">" (whitespace, line breaks, attributes) is dropped with it, and a
  self-closing tag is dropped whole.
- A tag name whose ">" never comes (another "<" or the end of the reply arrives first, or more than `_TAIL_LIMIT`
  characters follow it) still opens or closes its block, and the text after the name stays text. A tag cut off by
  the end of the reply before its name is complete is dropped.
- Blocks holding only whitespace are dropped.

Tag names are case-insensitive and may carry up to three spaces or tabs before them and around the slash.
"""

from __future__ import annotations

import re
from typing import Literal

SegmentKind = Literal["speech", "action"]
#: One block of a seat's reply: what kind of contribution it is and its clean Markdown text.
Segment = tuple[SegmentKind, str]

_NAMES: tuple[SegmentKind, ...] = ("speech", "action")
#: "<", an optional "/" and a complete tag name: a following letter, digit, "_" or "-" makes another word of it.
_HEAD = re.compile(r"<[ \t]{0,3}(/)?[ \t]{0,3}(speech|action)(?![A-Za-z0-9_-])", re.IGNORECASE)
#: The most characters a tag may hold between its name and its ">"; the parser holds back no more than this.
_TAIL_LIMIT = 32


def _kind(name: str) -> SegmentKind:
    return "action" if name.casefold() == "action" else "speech"


def _skip_space(text: str, index: int) -> int:
    end = index
    while end < len(text) and end - index < 3 and text[end] in " \t":
        end += 1
    return end


def _partial_head(fragment: str) -> bool:
    """Whether more characters could still turn this fragment, which starts with "<", into a tag name."""
    index = _skip_space(fragment, 1)
    if fragment[index : index + 1] == "/":
        index = _skip_space(fragment, index + 1)
    rest = fragment[index:].casefold()
    return any(name.startswith(rest) for name in _NAMES)


class SeatOutputParser:
    """Split a seat's streamed reply into ordered speech and action blocks without ever exposing a tag."""

    def __init__(self) -> None:
        #: Every block so far as [kind, raw text]; only the last one can still grow.
        self._blocks: list[list[str]] = []
        #: Whether the last block is still open: an explicit block before its closing tag, or untagged text.
        self._open = False
        #: Whether the open block came from an opening tag rather than untagged text.
        self._tagged = False
        self._pending = ""
        self._done = False

    def feed(self, chunk: str) -> None:
        """Read the next chunk of the reply."""
        if self._done:
            raise RuntimeError("The reply is already complete.")
        buffer, self._pending = self._pending + chunk, ""
        self._consume(buffer, final=False)

    def close(self) -> tuple[Segment, ...]:
        """End the reply: a held-back fragment is resolved, the last block ends, and every block is returned."""
        if not self._done:
            buffer, self._pending = self._pending, ""
            self._consume(buffer, final=True)
            self._done = True
            self._open = False
        return self.segments

    @property
    def segments(self) -> tuple[Segment, ...]:
        """The non-empty blocks read so far, in order; the last may still grow until the reply is closed."""
        return tuple((kind, text) for kind, text in (self._clean(block) for block in self._blocks) if text)

    def first(self) -> tuple[SegmentKind, str, bool] | None:
        """The first non-empty block with whether it has ended; None until one has any text."""
        for index, block in enumerate(self._blocks):
            kind, text = self._clean(block)
            if text:
                return kind, text, self._done or index < len(self._blocks) - 1 or not self._open
        return None

    @staticmethod
    def _clean(block: list[str]) -> Segment:
        return _kind(block[0]), block[1].replace("\r\n", "\n").strip()

    def _consume(self, buffer: str, *, final: bool) -> None:
        index = 0
        while (start := buffer.find("<", index)) >= 0:
            self._text(buffer[index:start])
            after = self._token(buffer, start, final=final)
            if after is None:
                self._pending = buffer[start:]
                return
            index = after
        self._text(buffer[index:])

    def _token(self, buffer: str, start: int, *, final: bool) -> int | None:
        """Read the "<" at `start`; return where reading resumes, or None to wait for more of the reply."""
        head = _HEAD.match(buffer, start)
        if head is None:
            if not _partial_head(buffer[start:]):
                self._text("<")
                return start + 1
            # The fragment may still become a tag name; at the end of the reply it was cut off and is dropped.
            return len(buffer) if final else None
        closing, kind, index = bool(head.group(1)), _kind(head.group(2)), head.end()
        for end in range(index, min(len(buffer), index + _TAIL_LIMIT + 1)):
            if buffer[end] == ">":
                if not buffer[index:end].rstrip().endswith("/"):
                    self._tag(closing=closing, kind=kind)
                return end + 1
            if buffer[end] == "<":
                break
        else:
            if len(buffer) - index <= _TAIL_LIMIT and not final:
                return None
        # The tag never closes: its name still opens or closes a block, and what follows it is text.
        self._tag(closing=closing, kind=kind)
        return index

    def _tag(self, *, closing: bool, kind: SegmentKind) -> None:
        if closing:
            # Untagged text runs on past a stray closing tag; an explicit block ends at any closing tag.
            if self._open and self._tagged:
                self._open = False
            return
        self._blocks.append([kind, ""])
        self._open = self._tagged = True

    def _text(self, text: str) -> None:
        if not text:
            return
        if not self._open:
            self._blocks.append(["speech", ""])
            self._open, self._tagged = True, False
        self._blocks[-1][1] += text


def parse_seat_output(text: str) -> tuple[Segment, ...]:
    """The ordered speech and action blocks of a complete seat reply."""
    parser = SeatOutputParser()
    parser.feed(text)
    return parser.close()


__all__ = ["Segment", "SegmentKind", "SeatOutputParser", "parse_seat_output"]
