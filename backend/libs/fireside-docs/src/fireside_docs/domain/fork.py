"""Loro document forks for isolated staging edits, incremental deltas and 3-way container merge."""

from __future__ import annotations

import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import loro
from fireside_kernel.errors import ValidationError

from fireside_docs.domain.collaboration import (
    ROOT_DOC_KEY,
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

_INLINE_LIST_NODES = frozenset({"paragraph", "heading", "codeBlock", "wikiReference"})


@dataclass(frozen=True, kw_only=True)
class BodyMergeResult:
    """Result of three-way CRDT body analysis against a live collaborative document."""

    status: Literal["clean", "conflict"]
    base_markdown: str
    ours_markdown: str
    theirs_markdown: str
    merged_markdown: str | None = None
    conflicting_containers: tuple[str, ...] = ()
    reason: str | None = None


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
        raise ValidationError(
            "Document body baseline is unavailable in stored history. Refresh or regenerate the proposal."
        )
    return vv


def _open_stored_or_fallback(
    snapshot: bytes = b"",
    updates: Sequence[bytes] = (),
    *,
    markdown_fallback: str | None = None,
) -> loro.LoroDoc:
    if snapshot or updates:
        return open_body(snapshot, updates)
    live = open_body()
    if markdown_fallback:
        live.peer_id = 1
        write_document(live, document_from_markdown(markdown_fallback))
    return live


def _collect_reachable_containers(doc: loro.LoroDoc) -> tuple[set[str], set[str]]:
    """Return (all_reachable_container_ids, inline_textblock_children_list_ids) under the root doc map."""
    reachable: set[str] = set()
    inline_lists: set[str] = set()

    def walk_map(node_map: loro.LoroMap) -> None:
        reachable.add(str(node_map.id))
        node_name_entry = node_map.get("nodeName")
        node_name = node_name_entry.value if isinstance(node_name_entry, loro.ValueOrContainer.Value) else None

        attrs_entry = node_map.get("attributes")
        if isinstance(attrs_entry, loro.ValueOrContainer.Container) and isinstance(attrs_entry.container, loro.LoroMap):
            reachable.add(str(attrs_entry.container.id))

        children_entry = node_map.get("children")
        if isinstance(children_entry, loro.ValueOrContainer.Container) and isinstance(
            children_entry.container, loro.LoroList
        ):
            children_list = children_entry.container
            list_id = str(children_list.id)
            reachable.add(list_id)
            if isinstance(node_name, str) and node_name in _INLINE_LIST_NODES:
                inline_lists.add(list_id)
            for idx in range(len(children_list)):
                item = children_list.get(idx)
                if not isinstance(item, loro.ValueOrContainer.Container):
                    continue
                child = item.container
                if isinstance(child, loro.LoroText):
                    reachable.add(str(child.id))
                elif isinstance(child, loro.LoroMap):
                    walk_map(child)

    walk_map(doc.get_map(ROOT_DOC_KEY))
    return reachable, inline_lists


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
        live = _open_stored_or_fallback(snapshot, updates, markdown_fallback=markdown_fallback)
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
        markdown_fallback: str | None = None,
    ) -> bytes:
        """Re-fork at saved base frontiers, sync the revised AST and export the Loro delta."""
        live = _open_stored_or_fallback(snapshot, updates, markdown_fallback=markdown_fallback)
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


def _list_diff_positions(diff: loro.Diff.List) -> tuple[set[int], set[int]]:
    """Return (deleted_base_indices, insert_base_slots) for one LoroList diff."""
    pos = 0
    deleted: set[int] = set()
    inserts: set[int] = set()
    for item in diff.diff:
        if isinstance(item, loro.ListDiffItem.Retain):
            pos += item.retain
        elif isinstance(item, loro.ListDiffItem.Delete):
            deleted.update(range(pos, pos + item.delete))
            pos += item.delete
        elif isinstance(item, loro.ListDiffItem.Insert):
            inserts.add(pos)
    return deleted, inserts


def _overlapping_list_conflicts(
    ai_diff: Sequence[tuple[loro.ContainerID, loro.Diff]],
    human_diff: Sequence[tuple[loro.ContainerID, loro.Diff]],
) -> list[str]:
    """Detect concurrent block replacements or overlapping delete/insert edits on the same LoroList."""
    ai_lists = {str(cid): d for cid, d in ai_diff if isinstance(d, loro.Diff.List)}
    human_lists = {str(cid): d for cid, d in human_diff if isinstance(d, loro.Diff.List)}
    conflicts: list[str] = []
    for cid in sorted(ai_lists.keys() & human_lists.keys()):
        ai_del, ai_ins = _list_diff_positions(ai_lists[cid])
        h_del, h_ins = _list_diff_positions(human_lists[cid])
        if (ai_del & h_del) and (ai_ins or h_ins):
            conflicts.append(cid)
        elif (ai_del & h_ins) or (h_del & ai_ins):
            conflicts.append(cid)
    return conflicts


def analyze_body_merge(
    snapshot: bytes,
    updates: Sequence[bytes],
    base_frontiers: bytes,
    delta: bytes,
    *,
    catalog: LinkCatalog | None = None,
    markdown_fallback: str | None = None,
) -> BodyMergeResult:
    """Detect container-level conflicts between a live document and a staged Loro delta since base_frontiers."""
    live = _open_stored_or_fallback(snapshot, updates, markdown_fallback=markdown_fallback)
    theirs_md = document_markdown(read_document(live), catalog=catalog)
    try:
        base_f = _decode_frontiers(base_frontiers)
    except ValidationError:
        return BodyMergeResult(
            status="conflict",
            base_markdown=markdown_fallback or "",
            ours_markdown="",
            theirs_markdown=theirs_md,
            reason="missing_baseline",
        )
    if live.frontiers_to_vv(base_f) is None:
        return BodyMergeResult(
            status="conflict",
            base_markdown=markdown_fallback or "",
            ours_markdown="",
            theirs_markdown=theirs_md,
            reason="missing_baseline",
        )

    base_doc = live.fork_at(base_f)
    _configure_styles(base_doc)
    base_md = document_markdown(read_document(base_doc), catalog=catalog)

    ours_doc = live.fork_at(base_f)
    _configure_styles(ours_doc)
    if delta:
        apply_update(ours_doc, delta)
    ours_md = document_markdown(read_document(ours_doc), catalog=catalog)

    ai_diff = ours_doc.diff(base_f, ours_doc.oplog_frontiers).get_diff()
    human_diff = live.diff(base_f, live.oplog_frontiers).get_diff()
    if not human_diff:
        return BodyMergeResult(
            status="clean",
            base_markdown=base_md,
            ours_markdown=ours_md,
            theirs_markdown=theirs_md,
            merged_markdown=ours_md,
        )
    if not ai_diff:
        return BodyMergeResult(
            status="clean",
            base_markdown=base_md,
            ours_markdown=ours_md,
            theirs_markdown=theirs_md,
            merged_markdown=theirs_md,
        )

    base_reachable, base_inline_lists = _collect_reachable_containers(base_doc)
    ours_reachable, _ = _collect_reachable_containers(ours_doc)
    live_reachable, _ = _collect_reachable_containers(live)

    def sensitive_ids(diff_items: Sequence[tuple[loro.ContainerID, loro.Diff]]) -> set[str]:
        return {
            str(cid)
            for cid, d in diff_items
            if isinstance(d, (loro.Diff.Text, loro.Diff.Map))
            or (isinstance(d, loro.Diff.List) and str(cid) in base_inline_lists)
        }

    overlap = sorted(sensitive_ids(ai_diff) & sensitive_ids(human_diff))
    list_overlap = _overlapping_list_conflicts(ai_diff, human_diff)
    ai_base_touched = {str(cid) for cid, _ in ai_diff if str(cid) in base_reachable}
    human_base_touched = {str(cid) for cid, _ in human_diff if str(cid) in base_reachable}
    deleted_by_ai = sorted(cid for cid in human_base_touched if cid not in ours_reachable)
    deleted_by_human = sorted(cid for cid in ai_base_touched if cid not in live_reachable)
    conflicting = tuple(dict.fromkeys((*overlap, *list_overlap, *deleted_by_ai, *deleted_by_human)))
    if conflicting:
        return BodyMergeResult(
            status="conflict",
            base_markdown=base_md,
            ours_markdown=ours_md,
            theirs_markdown=theirs_md,
            conflicting_containers=conflicting,
            reason="overlapping_container" if (overlap or list_overlap) else "deleted_container",
        )

    merged_doc = open_body(export_snapshot(live))
    if delta:
        apply_update(merged_doc, delta)
    try:
        merged_tree = read_document(merged_doc)
    except ValidationError:
        return BodyMergeResult(
            status="conflict",
            base_markdown=base_md,
            ours_markdown=ours_md,
            theirs_markdown=theirs_md,
            reason="invalid_merged_structure",
        )
    merged_md = document_markdown(merged_tree, catalog=catalog)
    return BodyMergeResult(
        status="clean",
        base_markdown=base_md,
        ours_markdown=ours_md,
        theirs_markdown=theirs_md,
        merged_markdown=merged_md,
    )


def import_update_and_project(
    snapshot: bytes, updates: Sequence[bytes], delta: bytes, *, catalog: LinkCatalog | None = None
) -> str:
    """Import an incremental Loro update into a copy of the stored document and return its Markdown."""
    doc = open_body(snapshot, updates)
    apply_update(doc, delta)
    return document_markdown(read_document(doc), catalog=catalog)


__all__ = [
    "BodyMergeResult",
    "DocumentFork",
    "analyze_body_merge",
    "changed_containers_since",
    "import_update_and_project",
]
