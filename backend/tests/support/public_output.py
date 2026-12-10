"""Scripted model replies in the table's public output protocol."""

from __future__ import annotations


def narration(*beats: str) -> str:
    """A GM reply that publishes these reading beats: one narration block, the beats a blank line apart."""
    return "<narration>" + "\n\n".join(beats) + "</narration>"


__all__ = ["narration"]
