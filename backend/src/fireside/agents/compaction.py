"""Background compaction of durable agent sessions, shared by every role.

A turn always stores its full history. Once the history crosses the role's threshold, a background run summarizes
a snapshot of it while play continues on the full history. The summary replaces the snapshot only if the stored
session still begins with that exact snapshot; turns committed in the meantime stay verbatim after the summary.

Sessions are the loop's serialized message lists. Splicing compares and joins them as JSON, so it needs no
knowledge of the loop's message types.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from pydantic import JsonValue


def session_messages(session_json: str | None) -> list[JsonValue]:
    """The serialized messages of a stored session."""
    if not session_json:
        return []
    messages = json.loads(session_json)
    if not isinstance(messages, list):
        raise ValueError("An agent session is a list of messages.")
    return messages


@dataclass(frozen=True)
class CompactedSession:
    """A summary of one session snapshot."""

    #: The exact stored session that was summarized.
    snapshot_json: str
    #: The summary with the merged private records, followed by the snapshot's kept tail.
    messages_json: str

    @property
    def shrinks(self) -> bool:
        """Whether the summary is shorter than the snapshot it replaces."""
        return len(session_messages(self.messages_json)) < len(session_messages(self.snapshot_json))


def splice_session(compacted: CompactedSession, current_json: str) -> str | None:
    """Replace the snapshot at the head of the current session with its summary.

    Returns None when the current session no longer begins with the snapshot, for example after a model switch
    rewrote the history; the stale summary is then discarded and the next turn may compact again.
    """
    snapshot = session_messages(compacted.snapshot_json)
    current = session_messages(current_json)
    if len(current) < len(snapshot) or current[: len(snapshot)] != snapshot:
        return None
    spliced = [*session_messages(compacted.messages_json), *current[len(snapshot) :]]
    return json.dumps(spliced, ensure_ascii=False, separators=(",", ":"))


__all__ = ["CompactedSession", "session_messages", "splice_session"]
