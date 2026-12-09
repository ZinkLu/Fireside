"""Timing and thresholds of the in-process document collaboration rooms."""

from __future__ import annotations

from pydantic import BaseModel, Field


class CollabConfig(BaseModel):
    #: Edits pushed within this window are stored as one update row and acknowledged together after its commit.
    coalesce_s: float = Field(0.3, ge=0.0, le=5.0)
    #: The Markdown projection, link resolution and rule refresh wait this long after the last edit ...
    debounce_s: float = Field(1.5, ge=0.0, le=60.0)
    #: ... but never longer than this during continuous typing.
    max_wait_s: float = Field(5.0, ge=0.0, le=300.0)
    #: Interval of the periodic sweep over open rooms and the stored update log.
    sweep_s: float = Field(30.0, ge=0.05, le=3600.0)
    #: Compact once a room's update log reaches this many rows ...
    compact_updates: int = Field(64, ge=1, le=100_000)
    #: ... or this many bytes ...
    compact_bytes: int = Field(256 * 1024, ge=1, le=1 << 30)
    #: ... or has held uncompacted rows for this long.
    compact_age_s: float = Field(300.0, ge=0.0, le=86_400.0)
    #: After the last member leaves, a room stays open this long before it compacts and is evicted.
    idle_grace_s: float = Field(30.0, ge=0.0, le=3600.0)


__all__ = ["CollabConfig"]
