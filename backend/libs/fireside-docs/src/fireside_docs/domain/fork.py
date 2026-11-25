"""Loro document forks for isolated staging edits, incremental deltas and 3-way container merge."""

from __future__ import annotations

import re
import secrets
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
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
    ALLOWED_MARKS,
    ALLOWED_NODES,
    DocumentMark,
    DocumentNode,
    LinkCatalog,
    _normalize_attrs,
    _normalize_marks,
    document_from_markdown,
    document_markdown,
    validate_document,
)

_INLINE_LIST_NODES = frozenset({"paragraph", "heading", "codeBlock", "wikiReference"})
_NON_EMPTY_CONTAINER_NODES = frozenset({"doc", "blockquote", "listItem", "tableHeader", "tableCell"})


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
    live_frontiers: bytes = b""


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
    """Detect concurrent block replacements or overlapping delete/insert edits on the same LoroList.

    Pure concurrent insertions at the same block-list slot (no deletions on either side) are intentionally
    allowed to merge via CRDT because Loro keeps both whole blocks intact without interleaving text inside
    either block. Overlapping inline edits inside the same paragraph/heading are handled separately via
    `base_inline_lists` and `LoroText` overlap detection.
    """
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


def _map_get_val(container: loro.LoroMap, key: str) -> loro.LoroValue:
    entry = container.get(key)
    return entry.value if isinstance(entry, loro.ValueOrContainer.Value) else None


def _map_get_sub(container: loro.LoroMap, key: str) -> loro.Container | None:
    entry = container.get(key)
    return entry.container if isinstance(entry, loro.ValueOrContainer.Container) else None


def _index_containers_and_subtrees(doc: loro.LoroDoc) -> tuple[dict[str, loro.Container], dict[str, set[str]]]:
    """Index all reachable containers by ID and collect each node map's descendant container IDs."""
    by_id: dict[str, loro.Container] = {}
    subtrees: dict[str, set[str]] = {}

    def walk_map(node_map: loro.LoroMap) -> set[str]:
        mid = str(node_map.id)
        by_id[mid] = node_map
        desc: set[str] = {mid}
        attrs = _map_get_sub(node_map, "attributes")
        if isinstance(attrs, loro.LoroMap):
            aid = str(attrs.id)
            by_id[aid] = attrs
            desc.add(aid)
        children = _map_get_sub(node_map, "children")
        if isinstance(children, loro.LoroList):
            lid = str(children.id)
            by_id[lid] = children
            desc.add(lid)
            for idx in range(len(children)):
                item = children.get(idx)
                if not isinstance(item, loro.ValueOrContainer.Container):
                    continue
                child = item.container
                if isinstance(child, loro.LoroText):
                    tid = str(child.id)
                    by_id[tid] = child
                    desc.add(tid)
                elif isinstance(child, loro.LoroMap):
                    desc.update(walk_map(child))
        subtrees[mid] = desc
        return desc

    walk_map(doc.get_map(ROOT_DOC_KEY))
    return by_id, subtrees


def _read_text_container(text_container: loro.LoroText) -> list[DocumentNode]:
    nodes: list[DocumentNode] = []
    for delta in text_container.to_delta():
        if not isinstance(delta, loro.TextDelta.Insert) or not delta.insert:
            continue
        marks_list: list[DocumentMark] = []
        for key, val in (delta.attributes or {}).items():
            if val is None or val is False or key not in ALLOWED_MARKS:
                continue
            if key == "link":
                href = val.get("href") if isinstance(val, Mapping) else val if isinstance(val, str) else None
                if isinstance(href, str):
                    try:
                        marks_list.append(DocumentMark.from_dict({"type": "link", "attrs": {"href": href}}))
                    except ValidationError:
                        continue
            else:
                marks_list.append(DocumentMark(type=key))
        marks = _normalize_marks(marks_list)
        if nodes and nodes[-1].marks == marks:
            nodes[-1] = DocumentNode(type="text", text=(nodes[-1].text or "") + delta.insert, marks=marks)
        else:
            nodes.append(DocumentNode(type="text", text=delta.insert, marks=marks))
    return nodes


def _read_wiki_marks(raw: object) -> tuple[DocumentMark, ...]:
    if not isinstance(raw, list):
        return ()
    marks: list[DocumentMark] = []
    for item in raw:
        if isinstance(item, Mapping):
            try:
                marks.append(DocumentMark.from_dict(item))
            except ValidationError:
                continue
    return _normalize_marks(marks)


def _read_plain_map(node_map: loro.LoroMap) -> DocumentNode:
    node_name = _map_get_val(node_map, "nodeName")
    if not isinstance(node_name, str) or node_name not in ALLOWED_NODES:
        raise ValidationError(f"Invalid Loro document nodeName: {node_name!r}")
    attrs_sub = _map_get_sub(node_map, "attributes")
    deep_attrs = attrs_sub.get_deep_value() if isinstance(attrs_sub, loro.LoroMap) else None
    attrs = _normalize_attrs(node_name, deep_attrs if isinstance(deep_attrs, Mapping) else None)
    marks = _read_wiki_marks(_map_get_val(node_map, "marks")) if node_name == "wikiReference" else ()
    children: list[DocumentNode] = []
    children_sub = _map_get_sub(node_map, "children")
    if isinstance(children_sub, loro.LoroList):
        for idx in range(len(children_sub)):
            item = children_sub.get(idx)
            if not isinstance(item, loro.ValueOrContainer.Container):
                continue
            child = item.container
            if isinstance(child, loro.LoroText):
                t_nodes = _read_text_container(child)
                if node_name in ("codeBlock", "wikiReference"):
                    t_nodes = [DocumentNode(type="text", text=n.text or "") for n in t_nodes]
                children.extend(t_nodes)
            elif isinstance(child, loro.LoroMap):
                children.append(_read_plain_map(child))
    if not children and node_name in _NON_EMPTY_CONTAINER_NODES:
        children = [DocumentNode(type="paragraph")]
    return DocumentNode(type=node_name, attrs=attrs, content=tuple(children), marks=marks)


def _list_child_ids(container: loro.LoroList) -> list[str]:
    out: list[str] = []
    for idx in range(len(container)):
        item = container.get(idx)
        if isinstance(item, loro.ValueOrContainer.Container):
            out.append(str(item.container.id))
    return out


def _sequence_hunks(base_seq: Sequence[str], target_seq: Sequence[str]) -> list[tuple[int, int, tuple[str, ...]]]:
    hunks: list[tuple[int, int, tuple[str, ...]]] = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, base_seq, target_seq, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        if tag == "replace" and (i2 - i1) > 1 and (j2 - j1) > 1:
            paired = min(i2 - i1, j2 - j1)
            for k in range(paired - 1):
                hunks.append((i1 + k, i1 + k + 1, (target_seq[j1 + k],)))
            hunks.append((i1 + paired - 1, i2, tuple(target_seq[j1 + paired - 1 : j2])))
        else:
            hunks.append((i1, i2, tuple(target_seq[j1:j2])))
    return hunks


def _hunks_overlap(a: tuple[int, int, tuple[str, ...]], b: tuple[int, int, tuple[str, ...]]) -> bool:
    a1, a2, _ = a
    b1, b2, _ = b
    if a1 == a2 and b1 == b2:
        return False
    if a1 == a2:
        return b1 <= a1 < b2
    if b1 == b2:
        return a1 <= b1 < a2
    return max(a1, b1) < min(a2, b2)


def _merge_three_way_hunks(
    base_seq: Sequence[str],
    ours_seq: Sequence[str],
    live_seq: Sequence[str],
    *,
    ai_touched_items: set[str] | None = None,
) -> list[tuple[str, Literal["merged", "ours", "live"]]]:
    """Three-way merge of ordered sequences where `ours` wins overlapping hunks and non-overlapping `live` wins."""
    ours_hunks = _sequence_hunks(base_seq, ours_seq)
    live_hunks = _sequence_hunks(base_seq, live_seq)
    touched = ai_touched_items or set()

    # Classify each hunk as overlapping (with at least one deletion conflict) or disjoint.
    ours_overlaps = [any(_hunks_overlap(oh, lh) for lh in live_hunks) for oh in ours_hunks]
    live_overlaps = [any(_hunks_overlap(oh, lh) for oh in ours_hunks) for lh in live_hunks]

    # Build non-overlapping actions keyed by start index in base_seq.
    events: list[tuple[int, int, Literal["ours", "live"], tuple[str, ...]]] = []
    for oh, is_ov in zip(ours_hunks, ours_overlaps, strict=True):
        _ = is_ov
        events.append((oh[0], oh[1], "ours", oh[2]))
    for lh, is_ov in zip(live_hunks, live_overlaps, strict=True):
        if is_ov:
            continue
        li1, li2, l_ins = lh
        # Edit-vs-delete: if live deleted any base item modified by AI, prefer ours for those items.
        ai_edited_deleted = tuple(b_id for b_id in base_seq[li1:li2] if b_id in touched)
        if ai_edited_deleted:
            events.append((li1, li2, "ours", ai_edited_deleted))
        else:
            events.append((li1, li2, "live", l_ins))

    events.sort(key=lambda e: (e[0], e[1], 0 if e[2] == "live" else 1))
    result: list[tuple[str, Literal["merged", "ours", "live"]]] = []
    pos = 0
    for start, end, source, inserted in events:
        if start < pos:
            continue
        while pos < start:
            result.append((base_seq[pos], "merged"))
            pos += 1
        for item in inserted:
            result.append((item, source))
        pos = max(pos, end)
    while pos < len(base_seq):
        result.append((base_seq[pos], "merged"))
        pos += 1
    return result


@dataclass(frozen=True)
class _OursResolver:
    ai_touched: set[str]
    human_touched: set[str]
    base_by_id: dict[str, loro.Container]
    base_subtrees: dict[str, set[str]]
    ours_by_id: dict[str, loro.Container]
    live_by_id: dict[str, loro.Container]
    merged_by_id: dict[str, loro.Container]

    def _both_touched(self, cid: str) -> bool:
        return cid in self.ai_touched and cid in self.human_touched

    def _inline_list_conflicted(self, node_map_id: str, list_id: str) -> bool:
        if self._both_touched(list_id):
            return True
        desc = self.base_subtrees.get(node_map_id, ())
        if list_id in self.human_touched and any(
            cid in self.ai_touched and (cid in self.human_touched or cid not in self.live_by_id) for cid in desc
        ):
            return True
        return list_id in self.ai_touched and any(
            cid in self.human_touched and (cid in self.ai_touched or cid not in self.ours_by_id) for cid in desc
        )

    def _read_inline_children(
        self, node_map_id: str, children_list: loro.LoroList, node_name: str
    ) -> list[DocumentNode]:
        lcid = str(children_list.id)
        if self._inline_list_conflicted(node_map_id, lcid):
            ours_list = self.ours_by_id.get(lcid)
            if isinstance(ours_list, loro.LoroList):
                return self._read_plain_children(ours_list, node_name)
        children: list[DocumentNode] = []
        for idx in range(len(children_list)):
            item = children_list.get(idx)
            if not isinstance(item, loro.ValueOrContainer.Container):
                continue
            child = item.container
            if isinstance(child, loro.LoroText):
                tcid = str(child.id)
                ours_text = self.ours_by_id.get(tcid)
                src = ours_text if (self._both_touched(tcid) and isinstance(ours_text, loro.LoroText)) else child
                t_nodes = _read_text_container(src)
                if node_name in ("codeBlock", "wikiReference"):
                    t_nodes = [DocumentNode(type="text", text=n.text or "") for n in t_nodes]
                children.extend(t_nodes)
            elif isinstance(child, loro.LoroMap):
                children.append(self.resolve_map(child))
        return children

    def _read_plain_children(self, children_list: loro.LoroList, node_name: str) -> list[DocumentNode]:
        children: list[DocumentNode] = []
        for idx in range(len(children_list)):
            item = children_list.get(idx)
            if not isinstance(item, loro.ValueOrContainer.Container):
                continue
            child = item.container
            if isinstance(child, loro.LoroText):
                t_nodes = _read_text_container(child)
                if node_name in ("codeBlock", "wikiReference"):
                    t_nodes = [DocumentNode(type="text", text=n.text or "") for n in t_nodes]
                children.extend(t_nodes)
            elif isinstance(child, loro.LoroMap):
                children.append(_read_plain_map(child))
        return children

    def _resolve_block_node(self, cid: str, source: Literal["merged", "ours", "live"]) -> DocumentNode | None:
        if source == "ours":
            sub = self.ours_by_id.get(cid)
            return _read_plain_map(sub) if isinstance(sub, loro.LoroMap) else None
        if source == "live":
            sub = self.live_by_id.get(cid)
            return _read_plain_map(sub) if isinstance(sub, loro.LoroMap) else None
        sub = self.merged_by_id.get(cid)
        if isinstance(sub, loro.LoroMap):
            return self.resolve_map(sub)
        fallback = self.ours_by_id.get(cid) or self.base_by_id.get(cid)
        return _read_plain_map(fallback) if isinstance(fallback, loro.LoroMap) else None

    def _read_block_children(self, children_list: loro.LoroList) -> list[DocumentNode]:
        lcid = str(children_list.id)
        base_list = self.base_by_id.get(lcid)
        ours_list = self.ours_by_id.get(lcid)
        live_list = self.live_by_id.get(lcid)
        if not (
            isinstance(base_list, loro.LoroList)
            and isinstance(ours_list, loro.LoroList)
            and isinstance(live_list, loro.LoroList)
        ):
            return [
                self.resolve_map(item.container)
                for idx in range(len(children_list))
                if isinstance(item := children_list.get(idx), loro.ValueOrContainer.Container)
                and isinstance(item.container, loro.LoroMap)
            ]
        base_ids = _list_child_ids(base_list)
        ours_ids = _list_child_ids(ours_list)
        live_ids = _list_child_ids(live_list)
        ai_touched_blocks = {bid for bid in base_ids if (self.base_subtrees.get(bid, {bid}) & self.ai_touched)}
        chosen = _merge_three_way_hunks(base_ids, ours_ids, live_ids, ai_touched_items=ai_touched_blocks)
        nodes: list[DocumentNode] = []
        for cid, source in chosen:
            if (resolved := self._resolve_block_node(cid, source)) is not None:
                nodes.append(resolved)
        return nodes

    def resolve_map(self, node_map: loro.LoroMap) -> DocumentNode:
        mid = str(node_map.id)
        ours_map = self.ours_by_id.get(mid)
        meta_src = ours_map if (self._both_touched(mid) and isinstance(ours_map, loro.LoroMap)) else node_map
        node_name = _map_get_val(meta_src, "nodeName")
        if not isinstance(node_name, str) or node_name not in ALLOWED_NODES:
            raise ValidationError(f"Invalid Loro document nodeName: {node_name!r}")

        attrs_sub = _map_get_sub(node_map, "attributes")
        if isinstance(attrs_sub, loro.LoroMap):
            aid = str(attrs_sub.id)
            ours_attrs = self.ours_by_id.get(aid)
            attrs_src = ours_attrs if (self._both_touched(aid) and isinstance(ours_attrs, loro.LoroMap)) else attrs_sub
            deep_attrs = attrs_src.get_deep_value()
        else:
            deep_attrs = None
        attrs = _normalize_attrs(node_name, deep_attrs if isinstance(deep_attrs, Mapping) else None)
        marks = _read_wiki_marks(_map_get_val(meta_src, "marks")) if node_name == "wikiReference" else ()

        children_sub = _map_get_sub(node_map, "children")
        children: list[DocumentNode] = []
        if isinstance(children_sub, loro.LoroList):
            children = (
                self._read_inline_children(mid, children_sub, node_name)
                if node_name in _INLINE_LIST_NODES
                else self._read_block_children(children_sub)
            )
        if not children and node_name in _NON_EMPTY_CONTAINER_NODES:
            children = [DocumentNode(type="paragraph")]
        return DocumentNode(type=node_name, attrs=attrs, content=tuple(children), marks=marks)


def resolve_body_merge_ours(
    snapshot: bytes,
    updates: Sequence[bytes],
    base_frontiers: bytes,
    delta: bytes,
    *,
    catalog: LinkCatalog | None = None,
    markdown_fallback: str | None = None,
) -> tuple[DocumentNode, str] | None:
    """Resolve conflicting containers in favor of the proposal while keeping all non-conflicting live edits."""
    live = _open_stored_or_fallback(snapshot, updates, markdown_fallback=markdown_fallback)
    try:
        base_f = _decode_frontiers(base_frontiers)
    except ValidationError:
        return None
    if live.frontiers_to_vv(base_f) is None:
        return None

    base_doc = live.fork_at(base_f)
    _configure_styles(base_doc)
    ours_doc = live.fork_at(base_f)
    _configure_styles(ours_doc)
    if delta:
        apply_update(ours_doc, delta)
    merged_doc = open_body(export_snapshot(live))
    if delta:
        apply_update(merged_doc, delta)

    ai_touched = {str(cid) for cid, _ in ours_doc.diff(base_f, ours_doc.oplog_frontiers).get_diff()}
    human_touched = {str(cid) for cid, _ in live.diff(base_f, live.oplog_frontiers).get_diff()}
    base_by_id, base_subtrees = _index_containers_and_subtrees(base_doc)
    ours_by_id, _ = _index_containers_and_subtrees(ours_doc)
    live_by_id, _ = _index_containers_and_subtrees(live)
    merged_by_id, _ = _index_containers_and_subtrees(merged_doc)

    resolver = _OursResolver(
        ai_touched=ai_touched,
        human_touched=human_touched,
        base_by_id=base_by_id,
        base_subtrees=base_subtrees,
        ours_by_id=ours_by_id,
        live_by_id=live_by_id,
        merged_by_id=merged_by_id,
    )
    resolved_tree = validate_document(resolver.resolve_map(merged_doc.get_map(ROOT_DOC_KEY)))
    return resolved_tree, document_markdown(resolved_tree, catalog=catalog)


_FENCE_OPEN_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})(.*)$")
_LIST_ITEM_RE = re.compile(r"^([ \t]*)([-+*]|\d{1,9}[.)])([ \t]+|$)")


def _leading_columns(line: str) -> int:
    cols = 0
    for ch in line:
        if ch == " ":
            cols += 1
        elif ch == "\t":
            cols += 4 - (cols % 4)
        else:
            break
    return cols


def _match_fence_open(line: str, *, max_indent: int | None) -> tuple[str, int] | None:
    if max_indent is not None and _leading_columns(line) > max_indent:
        return None
    match = _FENCE_OPEN_RE.match(line)
    if match is None:
        return None
    fence, info = match.group(1), match.group(2)
    if fence[0] == "`" and "`" in info:
        return None
    return fence[0], len(fence)


def _is_fence_close(line: str, char: str, length: int, *, max_indent: int | None) -> bool:
    if max_indent is not None and _leading_columns(line) > max_indent:
        return False
    stripped = line.strip(" \t")
    return len(stripped) >= length and set(stripped) == {char}


def _list_content_indent(line: str) -> int | None:
    match = _LIST_ITEM_RE.match(line)
    if match is None:
        return None
    indent_str, marker, space = match.group(1), match.group(2), match.group(3)
    leading = _leading_columns(indent_str)
    if leading > 3:
        return None
    after_marker = leading + len(marker)
    cols = after_marker
    for ch in space:
        if ch == " ":
            cols += 1
        elif ch == "\t":
            cols += 4 - (cols % 4)
    space_cols = cols - after_marker
    # CommonMark caps blank/over-indented list marker spacing to one column.
    if space_cols == 0 or space_cols >= 5:
        space_cols = 1
    return after_marker + space_cols


def _next_non_blank_indices(lines: Sequence[str]) -> list[int]:
    n = len(lines)
    indices = [n] * n
    upcoming = n
    for idx in range(n - 1, -1, -1):
        if lines[idx].strip():
            upcoming = idx
        indices[idx] = upcoming
    return indices


def _advance_list_indent(line: str, *, has_current: bool, list_indent: int | None) -> int | None:
    if not has_current:
        return _list_content_indent(line)
    if list_indent is not None and _leading_columns(line) < list_indent:
        updated = _list_content_indent(line)
        if updated is not None:
            return updated
    return list_indent


def _split_markdown_blocks(markdown: str) -> list[str]:
    """Split Markdown on block-separating blank lines without tearing fenced code blocks or list continuations.

    Boundaries:
    - Backtick (```+) and tilde (~~~+) fenced code blocks stay atomic across any internal blank lines,
      including fences indented inside list items.
    - Indented list-item continuations (multi-paragraph list items, nested lists, or indented code blocks
      whose leading indentation meets the item's CommonMark content column) remain attached to their item.
    - Sibling top-level loose list items separated by blank lines still split into separate blocks so
      concurrent edits to distinct loose items merge independently.
    - Top-level 4-space indented code blocks (not emitted by canonical Fireside Markdown) still split on
      blank lines.
    """
    if not markdown:
        return []
    lines = markdown.split("\n")
    n = len(lines)
    next_non_blank = _next_non_blank_indices(lines)

    blocks: list[str] = []
    current: list[str] = []
    fence: tuple[str, int] | None = None
    list_indent: int | None = None

    for idx, line in enumerate(lines):
        max_indent = None if list_indent is not None else 3
        if fence is not None:
            current.append(line)
            if _is_fence_close(line, fence[0], fence[1], max_indent=max_indent):
                fence = None
            continue

        if current and line == "" and idx < n - 1:
            nxt = next_non_blank[idx]
            if list_indent is not None and nxt < n and _leading_columns(lines[nxt]) >= list_indent:
                current.append(line)
                continue
            blocks.append("\n".join(current))
            current = []
            list_indent = None
            continue

        list_indent = _advance_list_indent(line, has_current=bool(current), list_indent=list_indent)
        fence = _match_fence_open(line, max_indent=None if list_indent is not None else 3)
        current.append(line)

    if current:
        blocks.append("\n".join(current))
    return blocks


def three_way_merge_markdown_ours(base_markdown: str, ours_markdown: str, theirs_markdown: str) -> str:
    """Block-level 3-way fallback for proposals without Loro deltas: ours wins overlaps, theirs wins elsewhere."""
    base_blocks = _split_markdown_blocks(base_markdown)
    ours_blocks = _split_markdown_blocks(ours_markdown)
    theirs_blocks = _split_markdown_blocks(theirs_markdown)
    chosen = _merge_three_way_hunks(base_blocks, ours_blocks, theirs_blocks)
    return "\n\n".join(text for text, _ in chosen)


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
    live_frontiers = live.oplog_frontiers.encode()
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
            live_frontiers=live_frontiers,
        )
    if live.frontiers_to_vv(base_f) is None:
        return BodyMergeResult(
            status="conflict",
            base_markdown=markdown_fallback or "",
            ours_markdown="",
            theirs_markdown=theirs_md,
            reason="missing_baseline",
            live_frontiers=live_frontiers,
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
            live_frontiers=live_frontiers,
        )
    if not ai_diff:
        return BodyMergeResult(
            status="clean",
            base_markdown=base_md,
            ours_markdown=ours_md,
            theirs_markdown=theirs_md,
            merged_markdown=theirs_md,
            live_frontiers=live_frontiers,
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
            live_frontiers=live_frontiers,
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
            live_frontiers=live_frontiers,
        )
    merged_md = document_markdown(merged_tree, catalog=catalog)
    return BodyMergeResult(
        status="clean",
        base_markdown=base_md,
        ours_markdown=ours_md,
        theirs_markdown=theirs_md,
        merged_markdown=merged_md,
        live_frontiers=live_frontiers,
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
    "resolve_body_merge_ours",
    "three_way_merge_markdown_ours",
]
