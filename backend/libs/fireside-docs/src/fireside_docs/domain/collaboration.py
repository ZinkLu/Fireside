"""Loro CRDT storage and structural sync for collaborative rich-text documents.

Uses the `loro-prosemirror` container layout under root map `"doc"`:
  - `nodeName`: str (ProseMirror node type)
  - `attributes`: LoroMap (non-null node attributes)
  - `children`: LoroList of LoroMap (child nodes) and LoroText (text runs with rich-text marks)
  - `marks`: optional list of `{type, attrs?}` for inline non-text nodes such as `wikiReference`
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import ClassVar

import loro
from fireside_kernel.errors import ValidationError
from fireside_kernel.events import DomainEvent
from fireside_kernel.ids import EntityId
from pydantic import JsonValue

from fireside_docs.domain.document import (
    ALLOWED_MARKS,
    ALLOWED_NODES,
    DocumentMark,
    DocumentNode,
    _normalize_attrs,
    _normalize_marks,
    document_from_markdown,
    document_markdown,
    empty_document,
    validate_document,
)

ROOT_DOC_KEY = "doc"


@dataclass(frozen=True, kw_only=True)
class BodyChanged(DomainEvent):
    name: ClassVar[str] = "document.body"
    entity_id: EntityId
    update: bytes


def _configure_text_styles(doc: loro.LoroDoc) -> None:
    styles = loro.StyleConfigMap()
    styles.insert("bold", loro.ExpandType.After)
    styles.insert("italic", loro.ExpandType.After)
    styles.insert("code", loro.ExpandType.After)
    styles.insert("link", loro.ExpandType.Null)
    doc.config_text_style(styles)


def _import_bytes(doc: loro.LoroDoc, payload: bytes) -> None:
    if not payload:
        return
    try:
        doc.import_(payload)
    except (KeyboardInterrupt, SystemExit, asyncio.CancelledError):
        raise
    except BaseException as exc:
        raise ValidationError("Invalid Loro document update") from exc


def open_body(snapshot: bytes = b"", updates: Sequence[bytes] = ()) -> loro.LoroDoc:
    """Hydrate a LoroDoc from a baseline snapshot plus any appended incremental updates."""
    doc = loro.LoroDoc()
    _configure_text_styles(doc)
    _import_bytes(doc, snapshot)
    for update in updates:
        _import_bytes(doc, update)
    return doc


def apply_update(doc: loro.LoroDoc, update: bytes) -> None:
    """Import a binary Loro update or snapshot into an open LoroDoc."""
    if not update:
        raise ValidationError("Empty Loro document update")
    _import_bytes(doc, update)


def export_snapshot(doc: loro.LoroDoc) -> bytes:
    return doc.export(loro.ExportMode.Snapshot())


def export_updates(doc: loro.LoroDoc, since: loro.VersionVector) -> bytes:
    return doc.export(loro.ExportMode.Updates(since))


# ---------------------------------------------------------------------------
# LoroDoc -> DocumentNode reader
# ---------------------------------------------------------------------------


def _map_get_value(container: loro.LoroMap, key: str) -> loro.LoroValue:
    entry = container.get(key)
    if isinstance(entry, loro.ValueOrContainer.Value):
        return entry.value
    return None


def _map_get_container(container: loro.LoroMap, key: str) -> loro.Container | None:
    entry = container.get(key)
    if isinstance(entry, loro.ValueOrContainer.Container):
        return entry.container
    return None


def _to_loro_value(value: JsonValue) -> loro.LoroValue:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, list):
        return [_to_loro_value(item) for item in value]
    return {k: _to_loro_value(v) for k, v in value.items()}


def _marks_from_delta_attrs(attrs: Mapping[str, object] | None) -> tuple[DocumentMark, ...]:
    if not attrs:
        return ()
    marks: list[DocumentMark] = []
    for key, val in attrs.items():
        if val is None or val is False or key not in ALLOWED_MARKS:
            continue
        if key == "link":
            href = val.get("href") if isinstance(val, Mapping) else val if isinstance(val, str) else None
            if isinstance(href, str):
                try:
                    marks.append(DocumentMark.from_dict({"type": "link", "attrs": {"href": href}}))
                except ValidationError:
                    continue
        else:
            marks.append(DocumentMark(type=key))
    return _normalize_marks(marks)


def _marks_from_list(raw: object) -> tuple[DocumentMark, ...]:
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


def _read_text_nodes(text_container: loro.LoroText) -> list[DocumentNode]:
    nodes: list[DocumentNode] = []
    for delta in text_container.to_delta():
        if isinstance(delta, loro.TextDelta.Insert):
            text = delta.insert
            if not text:
                continue
            marks = _marks_from_delta_attrs(delta.attributes)
            if nodes and nodes[-1].marks == marks:
                nodes[-1] = DocumentNode(type="text", text=(nodes[-1].text or "") + text, marks=marks)
            else:
                nodes.append(DocumentNode(type="text", text=text, marks=marks))
    return nodes


def _read_children(node_map: loro.LoroMap, node_name: str) -> list[DocumentNode]:
    children_container = _map_get_container(node_map, "children")
    if not isinstance(children_container, loro.LoroList):
        return []
    children: list[DocumentNode] = []
    for idx in range(len(children_container)):
        item = children_container.get(idx)
        if not isinstance(item, loro.ValueOrContainer.Container):
            continue
        child = item.container
        if isinstance(child, loro.LoroText):
            text_nodes = _read_text_nodes(child)
            if node_name in ("codeBlock", "wikiReference"):
                text_nodes = [DocumentNode(type="text", text=n.text or "") for n in text_nodes]
            children.extend(text_nodes)
        elif isinstance(child, loro.LoroMap):
            children.append(_read_map_node(child))
    return children


def _read_map_node(node_map: loro.LoroMap) -> DocumentNode:
    node_name = _map_get_value(node_map, "nodeName")
    if not isinstance(node_name, str) or node_name not in ALLOWED_NODES:
        raise ValidationError(f"Invalid Loro document nodeName: {node_name!r}")

    attrs_container = _map_get_container(node_map, "attributes")
    deep_attrs = attrs_container.get_deep_value() if isinstance(attrs_container, loro.LoroMap) else None
    attrs = _normalize_attrs(node_name, deep_attrs if isinstance(deep_attrs, Mapping) else None)
    marks = _marks_from_list(_map_get_value(node_map, "marks")) if node_name == "wikiReference" else ()
    children = _read_children(node_map, node_name)
    if not children and node_name in ("doc", "blockquote", "listItem", "tableHeader", "tableCell"):
        children = [DocumentNode(type="paragraph")]
    return DocumentNode(type=node_name, attrs=attrs, content=tuple(children), marks=marks)


def read_document(doc: loro.LoroDoc) -> DocumentNode:
    """Read the Loro `"doc"` map into a validated DocumentNode AST."""
    root = doc.get_map(ROOT_DOC_KEY)
    if _map_get_value(root, "nodeName") is None:
        return empty_document()
    return validate_document(_read_map_node(root))


def project(doc: loro.LoroDoc) -> str:
    """Validate and project a LoroDoc into its canonical Markdown string."""
    return document_markdown(read_document(doc))


# ---------------------------------------------------------------------------
# DocumentNode -> LoroDoc structural writer (preserves unaffected IDs)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _TextRun:
    text: str
    segments: tuple[DocumentNode, ...]


@dataclass(frozen=True)
class _NodeSlot:
    node: DocumentNode


type _ChildSlot = _TextRun | _NodeSlot


def _group_children(nodes: Sequence[DocumentNode]) -> list[_ChildSlot]:
    slots: list[_ChildSlot] = []
    buf: list[DocumentNode] = []
    for child in nodes:
        if child.type == "text":
            if child.text:
                buf.append(child)
        else:
            if buf:
                slots.append(_TextRun(text="".join(n.text or "" for n in buf), segments=tuple(buf)))
                buf = []
            slots.append(_NodeSlot(node=child))
    if buf:
        slots.append(_TextRun(text="".join(n.text or "" for n in buf), segments=tuple(buf)))
    return slots


def _delta_marks_for(segments: Sequence[DocumentNode]) -> list[tuple[int, int, dict[str, loro.LoroValue]]]:
    spans: list[tuple[int, int, dict[str, loro.LoroValue]]] = []
    pos = 0
    for seg in segments:
        text = seg.text or ""
        end = pos + len(text)
        attrs: dict[str, loro.LoroValue] = {mark.type: _to_loro_value(mark.attr_dict()) for mark in seg.marks}
        spans.append((pos, end, attrs))
        pos = end
    return spans


def _apply_text_diff(container: loro.LoroText, current: str, target: str) -> None:
    if current == target:
        return
    left = 0
    limit = min(len(current), len(target))
    while left < limit and current[left] == target[left]:
        left += 1
    old_end, new_end = len(current), len(target)
    while old_end > left and new_end > left and current[old_end - 1] == target[new_end - 1]:
        old_end -= 1
        new_end -= 1
    if left < old_end:
        container.delete(left, old_end - left)
    if left < new_end:
        container.insert(left, target[left:new_end])


def _apply_mark_spans(container: loro.LoroText, segments: Sequence[DocumentNode]) -> None:
    for start, end, attrs in _delta_marks_for(segments):
        if end <= start:
            continue
        for key, value in attrs.items():
            container.mark(start, end, key, value)


def _sync_text(container: loro.LoroText, run: _TextRun) -> None:
    _apply_text_diff(container, container.to_string(), run.text)
    existing_nodes = _read_text_nodes(container)
    if tuple(existing_nodes) == run.segments or not run.text:
        return
    present_keys = {mark.type for node in existing_nodes for mark in node.marks}
    for key in present_keys:
        container.unmark(0, len(run.text), key)
    _apply_mark_spans(container, run.segments)


def _write_new_text(container: loro.LoroText, run: _TextRun) -> None:
    if not run.text:
        return
    container.insert(0, run.text)
    _apply_mark_spans(container, run.segments)


def _ensure_map_container(node_map: loro.LoroMap, key: str) -> loro.LoroMap:
    existing = _map_get_container(node_map, key)
    if isinstance(existing, loro.LoroMap):
        return existing
    created = node_map.insert_container(key, loro.LoroMap())
    if not isinstance(created, loro.LoroMap):
        raise ValidationError("Expected LoroMap container")
    return created


def _ensure_list_container(node_map: loro.LoroMap, key: str) -> loro.LoroList:
    existing = _map_get_container(node_map, key)
    if isinstance(existing, loro.LoroList):
        return existing
    created = node_map.insert_container(key, loro.LoroList())
    if not isinstance(created, loro.LoroList):
        raise ValidationError("Expected LoroList container")
    return created


def _sync_attrs(node_map: loro.LoroMap, node: DocumentNode) -> None:
    target = {k: _to_loro_value(v) for k, v in node.attr_dict().items()}
    attrs_map = _ensure_map_container(node_map, "attributes")
    for key in list(attrs_map.keys()):
        if key not in target:
            attrs_map.delete(key)
    for key, value in target.items():
        if _map_get_value(attrs_map, key) != value:
            attrs_map.insert(key, value)


def _sync_inline_marks(node_map: loro.LoroMap, node: DocumentNode) -> None:
    if node.marks:
        desired: list[loro.LoroValue] = [_to_loro_value(m.to_dict()) for m in node.marks]
        if _map_get_value(node_map, "marks") != desired:
            node_map.insert("marks", desired)
    elif node_map.get("marks") is not None:
        node_map.delete("marks")


def _child_matches_slot(container: loro.Container | None, slot: _ChildSlot) -> bool:
    if isinstance(slot, _TextRun):
        return isinstance(container, loro.LoroText)
    return isinstance(container, loro.LoroMap) and _map_get_value(container, "nodeName") == slot.node.type


def _child_equals_slot(container: loro.Container | None, slot: _ChildSlot) -> bool:
    if isinstance(slot, _TextRun):
        return isinstance(container, loro.LoroText) and tuple(_read_text_nodes(container)) == slot.segments
    if isinstance(container, loro.LoroMap) and _map_get_value(container, "nodeName") == slot.node.type:
        try:
            return _read_map_node(container) == slot.node
        except ValidationError:
            return False
    return False


def _insert_slot(children_list: loro.LoroList, pos: int, slot: _ChildSlot) -> None:
    if isinstance(slot, _TextRun):
        text_container = children_list.insert_container(pos, loro.LoroText())
        if not isinstance(text_container, loro.LoroText):
            raise ValidationError("Expected LoroText container")
        _write_new_text(text_container, slot)
    else:
        child_map = children_list.insert_container(pos, loro.LoroMap())
        if not isinstance(child_map, loro.LoroMap):
            raise ValidationError("Expected LoroMap container")
        _sync_map_node(child_map, slot.node)


def _sync_children(children_list: loro.LoroList, slots: Sequence[_ChildSlot]) -> None:
    existing: list[loro.Container | None] = []
    for idx in range(len(children_list)):
        item = children_list.get(idx)
        existing.append(item.container if isinstance(item, loro.ValueOrContainer.Container) else None)

    prefix = 0
    limit = min(len(existing), len(slots))
    while prefix < limit and _child_equals_slot(existing[prefix], slots[prefix]):
        prefix += 1

    old_end, new_end = len(existing), len(slots)
    while old_end > prefix and new_end > prefix and _child_equals_slot(existing[old_end - 1], slots[new_end - 1]):
        old_end -= 1
        new_end -= 1

    matched = 0
    shared = min(old_end - prefix, new_end - prefix)
    while matched < shared and _child_matches_slot(existing[prefix + matched], slots[prefix + matched]):
        target_slot = slots[prefix + matched]
        current = existing[prefix + matched]
        if isinstance(target_slot, _TextRun) and isinstance(current, loro.LoroText):
            _sync_text(current, target_slot)
        elif isinstance(target_slot, _NodeSlot) and isinstance(current, loro.LoroMap):
            _sync_map_node(current, target_slot.node)
        matched += 1

    del_start = prefix + matched
    if old_end > del_start:
        children_list.delete(del_start, old_end - del_start)
    for offset, slot in enumerate(slots[del_start:new_end]):
        _insert_slot(children_list, del_start + offset, slot)


def _sync_map_node(node_map: loro.LoroMap, node: DocumentNode) -> None:
    if _map_get_value(node_map, "nodeName") != node.type:
        node_map.insert("nodeName", node.type)
    _sync_attrs(node_map, node)
    _sync_inline_marks(node_map, node)
    _sync_children(_ensure_list_container(node_map, "children"), _group_children(node.content))


def write_document(doc: loro.LoroDoc, tree: DocumentNode) -> None:
    """Structurally diff a validated DocumentNode tree into a LoroDoc and commit."""
    validated = validate_document(tree)
    _sync_map_node(doc.get_map(ROOT_DOC_KEY), validated)
    doc.commit()


def replace_markdown(doc: loro.LoroDoc, markdown: str) -> DocumentNode:
    """Parse Markdown into a DocumentNode and structurally sync it into an open LoroDoc."""
    tree = document_from_markdown(markdown)
    write_document(doc, tree)
    return tree


def initial_body_state(markdown: str) -> bytes:
    """Seed a deterministic initial Loro snapshot (`peer_id = 1`) from Markdown."""
    doc = loro.LoroDoc()
    doc.peer_id = 1
    _configure_text_styles(doc)
    write_document(doc, document_from_markdown(markdown))
    return export_snapshot(doc)


__all__ = [
    "ROOT_DOC_KEY",
    "BodyChanged",
    "apply_update",
    "export_snapshot",
    "export_updates",
    "initial_body_state",
    "open_body",
    "project",
    "read_document",
    "replace_markdown",
    "write_document",
]
