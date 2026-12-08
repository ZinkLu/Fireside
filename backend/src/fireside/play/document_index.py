"""The seam to the full-text index over the documents of immutable snapshots."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from typing import Protocol

from fireside.models.document_index import DocumentMatches, IndexDocument, IndexDrift, IndexRebuild, SnapshotRef


class DocumentIndex(Protocol):
    """Find documents across module versions, world snapshots and rule snapshots.

    A snapshot never changes once it is stored, so the index only gains and loses whole snapshots. The storage
    that keeps the snapshots indexes each one in the write that stores it; the composition root binds the
    implementation.
    """

    async def index_snapshot(self, snapshot: SnapshotRef, documents: Sequence[IndexDocument]) -> None:
        """Index a snapshot's documents once; a snapshot the index already holds is left as it is."""
        ...

    async def delete_snapshot(self, snapshot: SnapshotRef) -> None:
        """Remove a snapshot's documents from the index."""
        ...

    async def search(
        self,
        snapshots: Sequence[SnapshotRef],
        query: str,
        *,
        doc_type: str | None = None,
        exclude: Collection[tuple[str, str]] = (),
        limit: int | None = None,
    ) -> DocumentMatches:
        """Find documents of these snapshots, best first: an exact name or alias, then name and alias hits above
        body hits, then module before world before rule.

        Documents that match every word of the query come back when there are any; otherwise those that match
        some of its words do, marked partial. `doc_type` keeps one document type. `exclude` names documents to
        leave out as (snapshot ID, document ID): the world documents a module version overrides.
        """
        ...

    async def drift(self) -> IndexDrift:
        """How the index differs from the stored snapshots; empty when it is level with them."""
        ...

    async def rebuild(self, *, full: bool = False) -> IndexRebuild:
        """Bring the index level with the stored snapshots: only the difference, or everything when `full`.
        Running it again changes nothing."""
        ...


__all__ = ["DocumentIndex"]
