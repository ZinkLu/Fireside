"""The live draft of an AI turn: the first reading beat of its public output while the model is still writing it.

A draft never runs ahead of the reader and never shows what the turn will not publish. It shows the first beat of the
turn's first public block, the GM's narration or an AI seat's or voiced figure's speech or action, and holds there once
that beat is settled; the rest of the turn reaches the table only as committed events, which the reader takes one beat
at a time. Text outside the blocks the role may write never shows. Drafts are presentation only and never touch table
state.
"""

from __future__ import annotations

from collections.abc import Hashable
from typing import NamedTuple

from fireside.play.public_output import BlockKind, PublicOutputParser
from fireside.play.reading import first_beat

#: What a draft line shows: GM narration, or a character's speech or action.
DraftField = BlockKind

#: The part a draft has read before the turn's first update.
_NO_PART: Hashable = object()


class Draft(NamedTuple):
    field: DraftField
    text: str


class LiveDraft:
    """Follow one AI turn's streamed text parts and report its draft, free of any tag and any private text.

    Each update names the text part it belongs to, and the stream reports a part's cumulative text. A new part ends
    the one before it together with any block still open in it, so the text a model writes after a tool call, or in a
    later response, never continues an earlier block. Every public block of the turn is published, so the first one
    the turn writes is the first the table will read: once its first beat is settled, the draft holds there.
    """

    def __init__(self, kinds: frozenset[BlockKind]) -> None:
        self._kinds = kinds
        self._part: Hashable = _NO_PART
        self._seen = ""
        self._parser = PublicOutputParser(kinds)
        self._draft: Draft | None = None
        self._settled = False

    def update(self, part: Hashable, cumulative: str) -> Draft | None:
        """Read the text a part holds so far and return the current draft, or None while there is nothing to show."""
        if self._settled:
            return self._draft
        if part != self._part:
            if self._part is not _NO_PART:
                # The part before ended: a block still open in it has ended too.
                self._parser.close()
                if self._show() is not None:
                    return self._draft
            self._part, self._seen, self._parser = part, "", PublicOutputParser(self._kinds)
        elif not cumulative.startswith(self._seen):
            # A part's text only grows; should it ever be rewritten, read it again from its start.
            self._seen, self._parser = "", PublicOutputParser(self._kinds)
        delta, self._seen = cumulative[len(self._seen) :], cumulative
        self._parser.feed(delta)
        return self._show()

    def _show(self) -> Draft | None:
        block = self._parser.first()
        if block is None:
            return None
        kind, text, ended = block
        beat, self._settled = first_beat(text, final=ended)
        self._draft = Draft(kind, beat) if beat else None
        return self._draft


__all__ = ["Draft", "DraftField", "LiveDraft"]
