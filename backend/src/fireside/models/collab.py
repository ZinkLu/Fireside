"""Serializable values exchanged across the document collaboration seam."""

from __future__ import annotations

from typing import Literal

from fireside.models.base import FrozenModel
from fireside.models.ids import EntityId

DocumentChangeKind = Literal["update", "reset", "removed"]


class DocumentSync(FrozenModel):
    """What a member needs to catch up with a document room.

    `update` holds the Loro operations the member's version lacks (a full snapshot for an empty version), and
    `version` is the encoded Loro version vector the room has stored durably: whatever the member has beyond it, it
    pushes again.
    """

    update: bytes
    version: bytes


class DocumentAck(FrozenModel):
    """A pushed update is durable: `version` is the encoded version vector that the committed state covers."""

    version: bytes


class DocumentChange(FrozenModel):
    """A change that a room delivers to its members.

    `update` carries a Loro update for `kind="update"`. `reset` means the stored body was replaced by a new history
    (for example a module reference restored to its world original): members must drop their state and subscribe
    again. `removed` means the document no longer exists. `origin` names the member whose push produced the update,
    so that its own connection does not receive it back.
    """

    entity_id: EntityId
    kind: DocumentChangeKind
    update: bytes = b""
    origin: str | None = None


__all__ = ["DocumentAck", "DocumentChange", "DocumentChangeKind", "DocumentSync"]
