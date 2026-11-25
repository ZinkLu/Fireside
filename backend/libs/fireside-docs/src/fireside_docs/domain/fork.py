"""Loro document forks for isolated staging edits and incremental update export."""

from __future__ import annotations

import secrets
from collections.abc import Sequence

import loro
from fireside_kernel.errors import ValidationError

from fireside_docs.domain.collaboration import (
    apply_update,
    export_snapshot,
    export_updates,
    open_body,
    read_document,
    write_document,
)
from fireside_docs.domain.document import (
    DocumentNode,
    LinkCatalog,
    document_from_markdown,
    document_markdown,
    validate_document,
)


def _configure_styles(doc: loro.LoroDoc) -> None:
    styles = loro.StyleConfigMap()
    styles.insert("bold", loro.ExpandType.After)
    styles.insert("italic", loro.ExpandType.After)
    styles.insert("code", loro.ExpandType.After)
    styles.insert("link", loro.ExpandType.Null)
    doc.config_text_style(styles)


def _random_peer_id() -> int:
    """Pick a random non-reserved Loro peer ID (avoiding 0 and the seed peer 1)."""
    peer = secrets.randbits(63)
    while peer in (0, 1):
        peer = secrets.randbits(63)
    return peer


def _decode_frontiers(encoded: bytes) -> loro.Frontiers:
    try:
        return loro.Frontiers.decode(encoded)
    except BaseException as exc:  # noqa: BLE001 - convert Loro decode errors to domain validation
        raise ValidationError("Invalid Loro document frontiers") from exc


def _frontiers_to_vv(doc: loro.LoroDoc, frontiers: loro.Frontiers) -> loro.VersionVector:
    vv = doc.frontiers_to_vv(frontiers)
    if vv is None:
        raise ValidationError("Document frontiers are not present in the oplog")
    return vv


class DocumentFork:
    """Isolated Loro fork anchored at a document's base frontiers for one staging turn."""

    def __init__(
        self,
        live_snapshot: bytes,
        base_frontiers: bytes,
        base_markdown: str,
        *,
        fork: loro.LoroDoc,
        base_vv: loro.VersionVector,
    ) -> None:
        self._live_snapshot = live_snapshot
        self.base_frontiers = base_frontiers
        self.base_markdown = base_markdown
        self._fork = fork
        self._base_vv = base_vv
        self.commit_count = 0

    @classmethod
    def from_stored(
        cls,
        snapshot: bytes = b"",
        updates: Sequence[bytes] = (),
        *,
        catalog: LinkCatalog | None = None,
        markdown_fallback: str | None = None,
    ) -> DocumentFork:
        """Fork a live document at its current oplog frontiers."""
        if snapshot or updates:
            live = open_body(snapshot, updates)
        else:
            live = open_body()
            if markdown_fallback:
                live.peer_id = 1
                write_document(live, document_from_markdown(markdown_fallback))
        frontiers = live.oplog_frontiers
        base_bytes = frontiers.encode()
        base_vv = _frontiers_to_vv(live, frontiers)
        live_snapshot = export_snapshot(live)
        fork = live.fork_at(frontiers)
        _configure_styles(fork)
        fork.peer_id = _random_peer_id()
        base_markdown = document_markdown(read_document(fork), catalog=catalog)
        return cls(live_snapshot, base_bytes, base_markdown, fork=fork, base_vv=base_vv)

    @classmethod
    def empty(cls) -> DocumentFork:
        """Start an isolated fork for a newly created document."""
        return cls.from_stored()

    @classmethod
    def from_base_and_replace(
        cls,
        snapshot: bytes,
        updates: Sequence[bytes],
        base_frontiers: bytes,
        tree: DocumentNode,
        *,
        origin: str = "authoring:edit",
        message: str = "author proposal edit",
    ) -> bytes:
        """Re-fork at saved base frontiers, sync the revised AST and export the Loro delta."""
        live = open_body(snapshot, updates)
        frontiers = _decode_frontiers(base_frontiers)
        base_vv = _frontiers_to_vv(live, frontiers)
        fork = live.fork_at(frontiers)
        _configure_styles(fork)
        fork.peer_id = _random_peer_id()
        fork.set_next_commit_origin(origin)
        if message:
            fork.set_next_commit_message(message)
        write_document(fork, validate_document(tree))
        return export_updates(fork, base_vv)

    def read_tree(self) -> DocumentNode:
        return read_document(self._fork)

    def project(self, catalog: LinkCatalog | None = None) -> str:
        return document_markdown(read_document(self._fork), catalog=catalog)

    def commit_tree(self, tree: DocumentNode, *, origin: str, message: str = "") -> DocumentNode:
        """Apply one small structural diff commit on the fork."""
        validated = validate_document(tree)
        self._fork.set_next_commit_origin(origin)
        if message:
            self._fork.set_next_commit_message(message)
        write_document(self._fork, validated)
        self.commit_count += 1
        return read_document(self._fork)

    def export_delta(self) -> bytes:
        """Export all incremental Loro updates committed on this fork since its base."""
        return export_updates(self._fork, self._base_vv)

    def reset(self) -> None:
        """Discard all staged commits by re-forking cleanly from the saved base snapshot."""
        live = open_body(self._live_snapshot)
        frontiers = _decode_frontiers(self.base_frontiers)
        fork = live.fork_at(frontiers)
        _configure_styles(fork)
        fork.peer_id = _random_peer_id()
        self._fork = fork
        self._base_vv = _frontiers_to_vv(live, frontiers)
        self.commit_count = 0


def changed_containers_since(snapshot: bytes, updates: Sequence[bytes], base_frontiers: bytes) -> frozenset[str]:
    """Return the container IDs modified between base_frontiers and the current document head."""
    doc = open_body(snapshot, updates)
    base = _decode_frontiers(base_frontiers)
    head = doc.oplog_frontiers
    return frozenset(str(cid) for cid, _ in doc.diff(base, head).get_diff())


def import_update_and_project(
    snapshot: bytes, updates: Sequence[bytes], delta: bytes, *, catalog: LinkCatalog | None = None
) -> str:
    """Import an incremental Loro update into a copy of the stored document and return its Markdown."""
    doc = open_body(snapshot, updates)
    apply_update(doc, delta)
    return document_markdown(read_document(doc), catalog=catalog)


__all__ = ["DocumentFork", "changed_containers_since", "import_update_and_project"]
