"""The document collaboration seam: live rooms for document bodies.

Only serializable values cross it: document IDs, member names, Loro updates and encoded version vectors, and the
models in `fireside.models.collab`. The in-process implementation (`DocumentRooms`) holds hydrated bodies in memory;
a later remote collaboration server can implement the same protocol, single leader or sharded by document ID,
without changes to its callers or to the realtime protocol.

The seam owns its durability: it commits in transactions of its own and never joins a caller's. Callers therefore
never hold a write transaction while they wait on it; the barriers refuse to run inside one.

Errors tell a member whether retrying can succeed. Validation errors (bytes that are not a Loro update or version),
`NotFound` and access errors are final. `DocumentOutOfSync` and `DocumentUnavailable` are not: the member subscribes
again with its version and sends what the room still lacks.
"""

from __future__ import annotations

from typing import Protocol

from fireside_docs.document import LinkCatalog
from fireside_kernel.errors import ErrorCode, PreconditionFailed
from fireside_kernel.events import EventBus

from fireside.models.collab import DocumentAck, DocumentChange, DocumentSync
from fireside.models.ids import EntityId, WorldId


class DocumentProjectionHook(Protocol):
    """Workshop operations performed in the same transaction as the Markdown projection."""

    async def catalog_for(self, container_id: WorldId, /) -> LinkCatalog: ...

    async def after_projection(self, container_id: WorldId, added_targets: frozenset[str]) -> None: ...


class DocumentListener(Protocol):
    """Receives the changes of a room the member joined, synchronously and in order."""

    def __call__(self, change: DocumentChange, /) -> None: ...


class DocumentOutOfSync(PreconditionFailed):
    """A pushed update builds on operations the room does not have; the member must subscribe again."""

    def __init__(self) -> None:
        super().__init__(
            ErrorCode.E_AUTHORING_CONFLICT, "The update builds on changes the server does not have; subscribe again"
        )


class DocumentUnavailable(PreconditionFailed):
    """The room cannot take or store edits right now (shutting down, or a store failed); retry later."""

    def __init__(self, message: str = "The document cannot be edited right now; try again") -> None:
        super().__init__(ErrorCode.E_INTERRUPTED, message)


class DocumentCollab(Protocol):
    async def join(
        self, entity_id: EntityId, member: str, listener: DocumentListener, *, version: bytes | None = None
    ) -> DocumentSync:
        """Join a document's room.

        Return the operations a member at `version` lacks (a full snapshot for no version) and the version the room
        has stored durably. The member then pushes whatever it has beyond that stored version.
        """
        ...

    async def leave(self, entity_id: EntityId, member: str) -> None:
        """Leave a room. The last member's departure stores and projects the room at once."""
        ...

    async def push(self, entity_id: EntityId, update: bytes, *, member: str) -> DocumentAck:
        """Apply a member's update and deliver it to the other members at once.

        Return once the update is durably committed, never earlier.
        """
        ...

    async def flush(self, entity_id: EntityId) -> None:
        """Barrier: once it returns, the document's stored body and `body_markdown` include every accepted edit."""
        ...

    async def flush_container(self, container_id: WorldId) -> None:
        """Barrier for every open document of one world, module or rule container."""
        ...

    async def flush_all(self) -> None:
        """Barrier for every open document."""
        ...


class ManagedDocumentCollab(DocumentCollab, Protocol):
    """The local adapter lifecycle used by the composition root and host."""

    def attach(self, bus: EventBus) -> None: ...

    async def start(self) -> None: ...

    async def close(self) -> None: ...


__all__ = [
    "DocumentCollab",
    "DocumentListener",
    "DocumentOutOfSync",
    "DocumentProjectionHook",
    "DocumentUnavailable",
    "ManagedDocumentCollab",
]
