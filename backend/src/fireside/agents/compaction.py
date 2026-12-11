"""Background compaction of durable agent sessions, for the native loop.

A turn always stores its full history. Once the history crosses the role's threshold, a background run summarizes
a snapshot of it while play continues on the full history. The snapshot is kept only as its length and a digest of its
messages: the summary replaces the snapshot only if the stored session still begins with exactly those messages, and
the turns committed in the meantime stay verbatim after the summary.

The window store splices serialized native messages by content and preserves any appended suffix.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from pydantic import JsonValue

from fireside.models.agents import ConversationWindow


def session_messages(session_json: str | None) -> list[JsonValue]:
    """The serialized messages of a stored session."""
    if not session_json:
        return []
    messages = json.loads(session_json)
    if not isinstance(messages, list):
        raise ValueError("An agent session is a list of messages.")
    return messages


def _digest(messages: Sequence[JsonValue]) -> str:
    """A digest of the messages that does not depend on how their JSON was spaced or how its keys were ordered."""
    canonical = json.dumps(list(messages), ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


@dataclass(frozen=True)
class SessionSnapshot:
    """The stored session a background summary was written from, as a fingerprint rather than a copy.

    `model_id` is the model the session was written for, `length` its number of messages and `digest` a digest of
    them. The write-back checks the stored session against it, so the snapshot's messages need not stay in memory
    while the summary is written.
    """

    model_id: str
    length: int
    digest: str

    @classmethod
    def of(cls, model_id: str, session_json: str) -> SessionSnapshot:
        messages = session_messages(session_json)
        return cls(model_id=model_id, length=len(messages), digest=_digest(messages))

    def shrinks(self, compacted_json: str) -> bool:
        """Whether the summary with its kept tail has fewer messages than the snapshot it replaces."""
        return len(session_messages(compacted_json)) < self.length

    def splice(self, compacted_json: str, current_json: str) -> str | None:
        """Replace the snapshot at the head of the current session with its summary and kept tail.

        The messages committed after the snapshot follow verbatim, in order. Returns None when the current session no
        longer begins with the snapshot, for example after a model switch rewrote the history; the stale summary is
        then discarded and a later turn may compact again.
        """
        current = session_messages(current_json)
        if len(current) < self.length or _digest(current[: self.length]) != self.digest:
            return None
        spliced = [*session_messages(compacted_json), *current[self.length :]]
        return json.dumps(spliced, ensure_ascii=False, separators=(",", ":"))


class WindowStore(Protocol):
    """The native loop's active windows, addressed by opaque conversation keys."""

    async def load(self, key: str) -> ConversationWindow | None: ...

    async def save(
        self,
        key: str,
        window: ConversationWindow,
        *,
        previous: ConversationWindow | None,
        after_commit: Callable[[ConversationWindow], Awaitable[None]] | None = None,
    ) -> ConversationWindow:
        """Reconcile a publication with its original window and notify after the outer write commits."""
        ...

    async def splice(self, key: str, snapshot: SessionSnapshot, compacted_json: str) -> bool: ...


__all__ = ["SessionSnapshot", "WindowStore", "session_messages"]
