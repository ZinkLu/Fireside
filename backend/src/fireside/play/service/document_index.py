"""Offline maintenance of the document index."""

from __future__ import annotations

from fireside_ioc import BaseService

from fireside.models.document_index import IndexDrift, IndexRebuild
from fireside.play.document_index import DocumentIndex


class DocumentIndexService(BaseService):
    """Compare the index with the stored snapshots and bring it level with them.

    Snapshots are indexed in the write that stores them, so the index is level in normal operation. It drifts only
    when the database was changed behind the application, for example by restoring part of a backup.
    """

    index: DocumentIndex

    async def drift(self) -> IndexDrift:
        """The snapshots the index lacks and those it holds without a stored snapshot."""
        return await self.index.drift()

    async def rebuild(self, *, full: bool = False) -> IndexRebuild:
        """Index what is missing and remove what is stale, or rebuild everything when `full`. Run it inside a
        write transaction; running it again changes nothing."""
        return await self.index.rebuild(full=full)


__all__ = ["DocumentIndexService"]
