"""The full-text index over immutable snapshot documents, kept in SQLite FTS5."""

from __future__ import annotations

from collections.abc import Callable, Collection, Sequence

from sqlalchemy import Connection
from sqlalchemy.exc import SQLAlchemyError

from fireside_models.document_index import DocumentMatches, IndexDocument, IndexDrift, IndexRebuild, SnapshotRef
from fireside_store import document_fts
from fireside_store.orm.errors import translate_db_error
from fireside_store.orm.repository import BaseRepository


class DocumentIndexRepository(BaseRepository):
    """Write-once rows, one per snapshot document. Nothing here follows a workspace being edited: the snapshot
    repositories index a snapshot in the transaction that stores it, and a stored snapshot never changes."""

    async def _sync[T](self, work: Callable[[Connection], T]) -> T:
        """Run index maintenance on the current transaction's connection."""
        try:
            return await (await self._session.connection()).run_sync(work)
        except SQLAlchemyError as exc:
            raise translate_db_error(exc) from exc

    async def indexed(self, snapshot: SnapshotRef) -> bool:
        return (await self._execute(document_fts.is_indexed(snapshot))).first() is not None

    async def index_snapshot(self, snapshot: SnapshotRef, documents: Sequence[IndexDocument]) -> None:
        """Index a snapshot's documents once; a snapshot the index already holds is left as it is."""
        if await self.indexed(snapshot):
            return
        if rows := document_fts.fts_rows(snapshot, documents):
            await self._execute(document_fts.insert_rows(), rows)

    async def index_stored(self, snapshot: SnapshotRef) -> None:
        """Index a snapshot from its stored row unless the index already holds it."""
        await self._sync(lambda conn: document_fts.index_stored(conn, snapshot))

    async def delete_snapshot(self, snapshot: SnapshotRef) -> None:
        await self._execute(document_fts.delete_snapshot(snapshot))

    async def remove_stale(self) -> None:
        """Drop the documents of snapshots that are no longer stored, or that no module version pins any more."""
        await self._sync(document_fts.remove_stale)

    async def search(
        self,
        snapshots: Sequence[SnapshotRef],
        query: str,
        *,
        doc_type: str | None = None,
        exclude: Collection[tuple[str, str]] = (),
        limit: int | None = None,
    ) -> DocumentMatches:
        """Find documents of these snapshots, best first.

        Documents that match every word of the query come back when there are any; otherwise those that match
        some of its words do, marked partial. `exclude` names documents to leave out as (snapshot ID, document ID).
        """
        expressions = document_fts.match_expressions(query)
        if not snapshots or not expressions:
            return DocumentMatches()
        found = DocumentMatches()
        # One row past the limit tells whether more matched; the excluded documents are fetched on top of it.
        fetch = None if limit is None else limit + len(exclude) + 1
        for expression in expressions:
            statement = document_fts.search_statement(
                expression, snapshots, query=query, doc_type=doc_type, limit=fetch
            )
            rows = (await self._execute(statement)).all()
            found = document_fts.matches(rows, exclude=exclude, limit=limit, partial=expression != expressions[0])
            if found.hits:
                break
        return found

    async def drift(self) -> IndexDrift:
        """How the index differs from the stored snapshots; empty when it is level with them."""
        return await self._sync(document_fts.drift)

    async def rebuild(self, *, full: bool = False) -> IndexRebuild:
        """Bring the index level with the stored snapshots: only the difference, or everything when `full`."""
        return await self._sync(lambda conn: document_fts.rebuild(conn, full=full))


__all__ = ["DocumentIndexRepository"]
