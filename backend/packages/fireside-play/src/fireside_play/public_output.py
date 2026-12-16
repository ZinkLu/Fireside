"""Read an AI turn's public output: the blocks it marks with protocol tags, parsed as they stream.

Every AI role that speaks on the main stage marks what the table may read. The front-stage Narrator writes its narration
in `<narration>...</narration>`. An AI seat, and a figure the Narrator voices, writes `<speech>...</speech>` for what
the character says aloud and `<action>...</action>` for what it visibly does, interleaved in the order things happen.
Only the content of a block the role may write is public. Everything else the model writes, before, between and after
its blocks and its tool calls, is private working text that no draft, event or replay shows, and the tags never reach
the table either: a block's content is clean Markdown.

The parser reads one text part of one model response, chunk by chunk, and holds back only a trailing fragment that may
still grow into a tag. Every view of it is therefore clean, its blocks only ever grow, and any split of the same text
into chunks yields the same blocks. A block never outlives its text part, so what the model writes after a tool call,
or in a later response, never continues a block from before it.

Malformed output is read as follows:

- Every protocol tag ends the open block. Only a complete opening tag begins a new one, so a block whose closing tag is
  missing ends where the next tag stands, and the last one ends with its text part.
- A closing tag ends the open block whichever kind it names; with no block open it is stray and dropped.
- The content of a block of a kind the role may not write, such as a Narrator's `<speech>` or a seat's `<narration>`, is
  dropped together with its tags.
- Whatever a tag holds between its name and its ">" (whitespace, line breaks, attributes) is dropped with it, and a
  self-closing tag is dropped whole.
- A tag name whose ">" never comes (another "<" or the end of the text part arrives first, or more than `_TAIL_LIMIT`
  characters follow it) is dropped. It still ends the open block, but it begins none, so the text after it stays
  private. A tag cut off by the end of the text part before its name is complete is dropped.
- Blocks holding only whitespace are dropped.
- Other markup, such as `<b>` or a comparison like `3 < 4`, is text: public inside a block, private outside one.

Tag names are case-insensitive and may carry up to three spaces or tabs before them and around the slash.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Final, Literal

#: The kinds of public block: the Narrator's narration, a character's speech and action.
BlockKind = Literal["narration", "speech", "action"]
#: One public block: its kind and its clean Markdown content.
Block = tuple[BlockKind, str]
#: What a character's line is made of, an AI seat's or a figure the GM voices.
SegmentKind = Literal["speech", "action"]
#: One block of a character's line: speech or action and its clean Markdown content.
Segment = tuple[SegmentKind, str]

#: What the front-stage Narrator publishes: its narration.
NARRATION: Final[frozenset[BlockKind]] = frozenset({"narration"})
#: What a character publishes, an AI seat or a figure the GM voices: what it says and what it does.
CHARACTER: Final[frozenset[BlockKind]] = frozenset({"speech", "action"})

_KINDS: Final[dict[str, BlockKind]] = {"narration": "narration", "speech": "speech", "action": "action"}
#: "<", an optional "/" and a complete tag name: a following letter, digit, "_" or "-" makes another word of it.
_HEAD = re.compile(r"<[ \t]{0,3}(/)?[ \t]{0,3}(narration|speech|action)(?![A-Za-z0-9_-])", re.IGNORECASE)
#: The most characters a tag may hold between its name and its ">"; the parser holds back no more than this.
_TAIL_LIMIT = 120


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
    return any(name.startswith(rest) for name in _KINDS)


def _clean(text: str) -> str:
    return text.replace("\r\n", "\n").strip()


@dataclass(slots=True)
class _Block:
    kind: BlockKind
    text: str = ""


class PublicOutputParser:
    """Split one streamed text part into the public blocks of a role, without ever exposing a tag or private text."""

    def __init__(self, kinds: frozenset[BlockKind]) -> None:
        #: The kinds of block this role may publish.
        self._kinds = kinds
        #: Every block so far, public or not; only the last one can still grow.
        self._blocks: list[_Block] = []
        #: Whether the last block is still open, before its closing tag.
        self._open = False
        self._pending = ""
        self._done = False

    def feed(self, chunk: str) -> None:
        """Read the next chunk of the text part."""
        if self._done:
            raise RuntimeError("The text part is already complete.")
        buffer, self._pending = self._pending + chunk, ""
        self._consume(buffer, final=False)

    def close(self) -> tuple[Block, ...]:
        """End the text part: a held-back fragment is resolved, the open block ends, and every public block returns."""
        if not self._done:
            buffer, self._pending = self._pending, ""
            self._consume(buffer, final=True)
            self._done = True
            self._open = False
        return self.blocks

    @property
    def blocks(self) -> tuple[Block, ...]:
        """The non-empty public blocks read so far, in order; the last may still grow until the part is closed."""
        return tuple(
            (block.kind, text) for block in self._blocks if block.kind in self._kinds and (text := _clean(block.text))
        )

    def first(self) -> tuple[BlockKind, str, bool] | None:
        """The first non-empty public block with whether it has ended; None until one has any text."""
        for index, block in enumerate(self._blocks):
            if block.kind in self._kinds and (text := _clean(block.text)):
                return block.kind, text, self._done or index < len(self._blocks) - 1 or not self._open
        return None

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
        """Read the "<" at `start`; return where reading resumes, or None to wait for more of the text part."""
        head = _HEAD.match(buffer, start)
        if head is None:
            if not _partial_head(buffer[start:]):
                self._text("<")
                return start + 1
            # The fragment may still become a tag name; at the end of the part it was cut off and is dropped.
            return len(buffer) if final else None
        closing, kind, index = bool(head.group(1)), _KINDS[head.group(2).casefold()], head.end()
        for end in range(index, min(len(buffer), index + _TAIL_LIMIT + 1)):
            if buffer[end] == ">":
                # Every tag ends the open block; only a complete opening tag that does not close itself begins one.
                self._open = False
                if not closing and not buffer[index:end].rstrip().endswith("/"):
                    self._blocks.append(_Block(kind))
                    self._open = True
                return end + 1
            if buffer[end] == "<":
                break
        else:
            if len(buffer) - index <= _TAIL_LIMIT and not final:
                return None
        # The tag never closes: it ends the open block and begins none, so what follows its name stays private.
        self._open = False
        return index

    def _text(self, text: str) -> None:
        # Text outside every block is private working text: it is never kept, so nothing can publish it.
        if text and self._open:
            self._blocks[-1].text += text


def parse_public_output(text: str, kinds: frozenset[BlockKind]) -> tuple[Block, ...]:
    """The public blocks of one complete text part."""
    parser = PublicOutputParser(kinds)
    parser.feed(text)
    return parser.close()


def public_blocks(texts: Iterable[str], kinds: frozenset[BlockKind]) -> tuple[Block, ...]:
    """The public blocks of a complete model response, each of its text parts read on its own."""
    return tuple(block for text in texts for block in parse_public_output(text, kinds))


def segments(blocks: Iterable[Block]) -> tuple[Segment, ...]:
    """A character's speech and action blocks; narration is never part of a character's line."""
    return tuple((kind, text) for kind, text in blocks if kind != "narration")


class TurnOutput:
    """The public blocks of one AI turn, gathered from each model response the turn completes.

    Every response counts: the blocks the model writes before, between and after its tool calls are published in the
    order it wrote them, so a block the table already saw as a draft is never lost. A block that repeats, word for
    word, one an earlier response of the same turn already holds is dropped, as when the model restates its narration
    after the harness asked it to finish the beat, so nothing is published twice.
    """

    def __init__(self, kinds: frozenset[BlockKind]) -> None:
        self.kinds = kinds
        self._blocks: list[Block] = []

    def add(self, texts: Sequence[str]) -> None:
        """Read one complete model response: the text of each of its text parts, in order.

        Consecutive identical text parts inside a single response (an occasional provider duplication) are collapsed
        before parsing while keeping deliberate repetition inside one text part intact.
        """
        unique_parts = [text for i, text in enumerate(texts) if i == 0 or text.strip() != texts[i - 1].strip()]
        earlier = set(self._blocks)
        self._blocks.extend(block for block in public_blocks(unique_parts, self.kinds) if block not in earlier)

    @property
    def blocks(self) -> tuple[Block, ...]:
        """The turn's public blocks so far, in the order the model wrote them."""
        return tuple(self._blocks)


__all__ = [
    "CHARACTER",
    "NARRATION",
    "Block",
    "BlockKind",
    "PublicOutputParser",
    "Segment",
    "SegmentKind",
    "TurnOutput",
    "parse_public_output",
    "public_blocks",
    "segments",
]
