"""A hydrated Loro body held in memory by a collaboration room.

The room imports pushed updates into it, answers version-vector sync requests from it, and tracks which operations
are already stored, so that each store writes only the operations it has not written before.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass

import loro
from fireside_kernel.errors import ValidationError

from fireside_docs.collaboration import export_snapshot, initial_body_state, open_body, project, read_document
from fireside_docs.document import DocumentNode, LinkCatalog, document_markdown


@dataclass(frozen=True, kw_only=True)
class Received:
    """The outcome of importing an update."""

    #: Some operations were new to the body.
    applied: bool
    #: Some operations wait for operations the body does not have.
    pending: bool


def _import(doc: loro.LoroDoc, payload: bytes) -> loro.ImportStatus:
    if not payload:
        raise ValidationError("Empty Loro document update")
    try:
        return doc.import_(payload)
    except (KeyboardInterrupt, SystemExit, asyncio.CancelledError):
        raise
    except BaseException as exc:
        raise ValidationError("Invalid Loro document update") from exc


def decode_version(encoded: bytes) -> loro.VersionVector:
    """Decode an encoded Loro version vector; an empty value is the empty version."""
    if not encoded:
        return loro.VersionVector()
    try:
        return loro.VersionVector.decode(encoded)
    except (KeyboardInterrupt, SystemExit, asyncio.CancelledError):
        raise
    except BaseException as exc:
        raise ValidationError("Invalid Loro document version") from exc


def _ranges(status: loro.ImportStatus) -> dict[int, tuple[int, int]]:
    inner = status.success.inner()
    return {peer: (start, end) for peer, (start, end) in inner.items()}


class LiveBody:
    """One document's Loro state plus the version of the operations already stored."""

    def __init__(self, doc: loro.LoroDoc, stored: loro.VersionVector) -> None:
        self._doc = doc
        self._stored = stored

    @classmethod
    def hydrate(cls, snapshot: bytes, updates: Sequence[bytes] = ()) -> LiveBody:
        """Open a stored snapshot plus its update rows; everything loaded counts as stored."""
        doc = open_body(snapshot, updates)
        return cls(doc, doc.oplog_vv)

    @classmethod
    def seed(cls, markdown: str) -> LiveBody:
        """Open the deterministic seed of a body that stores no history of its own yet.

        The seed (`peer_id = 1`) can be rebuilt from the Markdown at any time, so it counts as stored.
        """
        return cls.hydrate(initial_body_state(markdown))

    @property
    def version(self) -> bytes:
        return self._doc.oplog_vv.encode()

    @property
    def stored_version(self) -> bytes:
        """The version of the operations already stored."""
        return self._stored.encode()

    @property
    def frontiers(self) -> bytes:
        return self._doc.oplog_frontiers.encode()

    @property
    def unstored(self) -> bool:
        return not self._stored.includes_vv(self._doc.oplog_vv)

    def receive(self, update: bytes) -> Received:
        """Import a client's update. Raise ValidationError when the bytes are not a Loro update."""
        status = _import(self._doc, update)
        pending = status.pending is not None and not status.pending.is_empty
        return Received(applied=bool(_ranges(status)), pending=pending)

    def receive_stored(self, update: bytes) -> bool:
        """Import an update that another writer already stored, and count its operations as stored.

        Return whether anything was new.
        """
        status = _import(self._doc, update)
        ranges = _ranges(status)
        for peer, (start, end) in ranges.items():
            last = self._stored.get_last(peer)
            if (last + 1 if last is not None else 0) >= start:
                self._stored.extend_to_include_end_id(loro.ID(peer, end))
        return bool(ranges)

    def missing_for(self, version: bytes | None) -> bytes:
        """The operations a peer at `version` lacks: a full snapshot for an empty version."""
        vv = decode_version(version or b"")
        if vv.to_spans().is_empty:
            return export_snapshot(self._doc)
        return self._doc.export(loro.ExportMode.Updates(vv))

    def cut(self) -> tuple[bytes, bytes] | None:
        """The operations not stored yet, as one update, and the version they bring the store to."""
        current = self._doc.oplog_vv
        if self._stored.includes_vv(current):
            return None
        return self._doc.export(loro.ExportMode.Updates(self._stored)), current.encode()

    def mark_stored(self, version: bytes) -> None:
        self._stored.merge(decode_version(version))

    def snapshot(self) -> tuple[bytes, bytes]:
        """A full snapshot and the version it covers."""
        return export_snapshot(self._doc), self._doc.oplog_vv.encode()

    def document(self) -> DocumentNode:
        return read_document(self._doc)

    def markdown(self, catalog: LinkCatalog | None = None) -> str:
        return document_markdown(read_document(self._doc), catalog=catalog) if catalog else project(self._doc)


__all__ = ["LiveBody", "Received", "decode_version"]
