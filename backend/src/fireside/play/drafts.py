"""The live draft of an AI turn: the first reading beat of the reply while the model is still writing it.

A draft never runs ahead of the reader. It shows the first beat of the GM's narration, or of the first block of an AI
seat's reply, and holds there once the next beat begins; the rest of the reply reaches the table only as committed
events, which the reader takes one beat at a time. Drafts are presentation only and never touch table state.
"""

from __future__ import annotations

from typing import Literal, NamedTuple

from fireside.play.reading import first_beat
from fireside.play.seat_output import SeatOutputParser

#: What a draft line shows: GM narration, or an AI seat's speech or action.
DraftField = Literal["narration", "speech", "action"]


class Draft(NamedTuple):
    field: DraftField
    text: str


class LiveDraft:
    """Follow one AI turn's streamed reply and report its draft: the first beat only, free of any protocol tag.

    The model stream reports the cumulative text of the part it is writing. When a new part begins (the model wrote a
    note before a tool call and now writes its reply), the draft starts over from the new part.
    """

    def __init__(self, *, seat: bool) -> None:
        self._seat = seat
        self._seen = ""
        self._parser = SeatOutputParser()
        self._draft: Draft | None = None
        self._settled = False

    def update(self, cumulative: str) -> Draft | None:
        """Read the reply so far and return the current draft, or None while there is nothing to show."""
        if not cumulative.startswith(self._seen):
            self._seen, self._parser, self._draft, self._settled = "", SeatOutputParser(), None, False
        delta, self._seen = cumulative[len(self._seen) :], cumulative
        if self._settled:
            return self._draft
        if self._seat:
            self._parser.feed(delta)
            block = self._parser.first()
            if block is None:
                return None
            kind, text, ended = block
            beat, self._settled = first_beat(text, final=ended)
            self._draft = Draft(kind, beat) if beat else None
        else:
            beat, self._settled = first_beat(cumulative)
            self._draft = Draft("narration", beat) if beat else None
        return self._draft


__all__ = ["Draft", "DraftField", "LiveDraft"]
