"""The `///` beat-boundary protocol shared by committed prose events and streaming drafts."""

from __future__ import annotations

import re

#: A beat boundary is a line holding only this delimiter.
BEAT_DELIMITER = "///"

_BOUNDARY = re.compile(r"^[ \t]*///[ \t]*$", re.MULTILINE)


def split_beats(text: str) -> tuple[str, tuple[str, ...]]:
    """Split prose at standalone `///` lines into beats and return the clean Markdown with them."""
    beats = tuple(part.strip() for part in _BOUNDARY.split(text) if part.strip())
    return "\n\n".join(beats), beats


def draft_beats(text: str) -> tuple[str, tuple[str, ...]]:
    """Split streaming prose, holding back a trailing line that may still grow into a delimiter."""
    head, newline, tail = text.rpartition("\n")
    partial = tail.strip()
    if partial and len(partial) <= len(BEAT_DELIMITER) and set(partial) == {"/"}:
        text = head if newline else ""
    return split_beats(text)


__all__ = ["BEAT_DELIMITER", "draft_beats", "split_beats"]
