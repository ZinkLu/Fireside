"""Loro CRDT storage and structural sync for collaborative rich-text documents.

Uses the `loro-prosemirror` container layout under root map `"doc"`:
  - `nodeName`: str (ProseMirror node type)
  - `attributes`: LoroMap (non-null node attributes)
  - `children`: LoroList of LoroMap (child nodes) and LoroText (text runs with rich-text marks)
  - `marks`: optional list of `{type, attrs?}` for inline non-text nodes such as `wikiReference`
"""

from __future__ import annotations

import asyncio
from bisect import bisect_left
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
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


_TEXT_LINE_DIFF_THRESHOLD = 50_000
_TEXT_DIFF_TIMEOUT_MS = 200.0
_MAX_FINGERPRINT_CHARS = 4096
_EXACT_SCORE_BASE = 10_000
_EXACT_LEN_BONUS_MAX = 50
_SAME_TEXT_SCORE = 9_500
_SIMILAR_SCORE_SCALE = 9_300
_SAME_ATTRS_BONUS = 150
_MIN_MATCH_SIMILARITY = 0.35
_DP_FULL_CELL_LIMIT = 4096
_DP_BAND_WIDTH = 32
_HUNT_SZYMANSKI_PAIR_LIMIT = 50_000


def _apply_common_affix_diff(container: loro.LoroText, current: str, target: str) -> None:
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


def _apply_text_diff(container: loro.LoroText, current: str, target: str) -> None:
    if current == target:
        return
    if not current:
        container.insert(0, target)
        return
    if not target:
        container.delete(0, len(current))
        return
    if max(len(current), len(target)) <= _TEXT_LINE_DIFF_THRESHOLD:
        try:
            container.update(target, timeout_ms=_TEXT_DIFF_TIMEOUT_MS)
            return
        except ValueError:
            pass
    try:
        container.update_by_line(target, timeout_ms=_TEXT_DIFF_TIMEOUT_MS)
        return
    except ValueError:
        pass
    _apply_common_affix_diff(container, current, target)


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


@dataclass(frozen=True)
class _ChildSummary:
    kind: str
    segments: tuple[DocumentNode, ...] | None
    node: DocumentNode | None
    exact_key: object
    text: str
    shingles: Counter[str]
    shingle_total: int


def _freeze_json(value: JsonValue) -> object:
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, bool):
        return ("bool", value)
    if isinstance(value, (int, float)):
        return ("num", value)
    if isinstance(value, list):
        return ("list", tuple(_freeze_json(item) for item in value))
    return ("dict", tuple(sorted((k, _freeze_json(v)) for k, v in value.items())))


def _hashable_node(node: DocumentNode) -> tuple[object, ...]:
    return (
        node.type,
        node.text,
        tuple((k, _freeze_json(v)) for k, v in node.attrs),
        tuple((m.type, tuple((k, _freeze_json(v)) for k, v in m.attrs)) for m in node.marks),
        tuple(_hashable_node(child) for child in node.content),
    )


def _node_text(node: DocumentNode) -> str:
    ntype = node.type
    if ntype == "text":
        return node.text or ""
    if ntype == "hardBreak":
        return "\n"
    if ntype == "horizontalRule":
        return "---"
    if ntype == "sourceBlock":
        raw = node.attr("markdown")
        return raw if isinstance(raw, str) else ""
    if ntype == "wikiReference":
        target = str(node.attr("target") or "")
        label = "".join(child.text or "" for child in node.content)
        return f"[[{target}|{label}]]" if label and label != target else f"[[{target}]]"
    if ntype == "tableRow":
        return " | ".join(_node_text(child) for child in node.content)
    if ntype in ("paragraph", "heading", "codeBlock"):
        return "".join(_node_text(child) for child in node.content)
    return "\n".join(_node_text(child) for child in node.content)


def _sample_text(text: str) -> str:
    if len(text) <= _MAX_FINGERPRINT_CHARS:
        return text
    chunk = _MAX_FINGERPRINT_CHARS // 3
    mid = (len(text) - chunk) // 2
    return text[:chunk] + "\0" + text[mid : mid + chunk] + "\0" + text[-chunk:]


def _shingles(text: str) -> Counter[str]:
    if len(text) < 2:
        return Counter()
    sample = _sample_text(text)
    grams: list[str] = []
    n = len(sample)
    for i in range(n - 1):
        if ord(sample[i]) >= 128 or ord(sample[i + 1]) >= 128:
            grams.append(sample[i : i + 2])
    if n >= 3:
        for i in range(n - 2):
            sub = sample[i : i + 3]
            if sub.isascii():
                grams.append(sub)
    return Counter(grams)


def _shingle_similarity(
    a_text: str,
    a_fp: Counter[str],
    a_total: int,
    b_text: str,
    b_fp: Counter[str],
    b_total: int,
) -> float:
    if not a_text or not b_text:
        return 0.0
    if a_text == b_text:
        return 1.0
    if a_total == 0 or b_total == 0:
        return SequenceMatcher(None, a_text, b_text, autojunk=False).ratio()
    small, large = (a_fp, b_fp) if len(a_fp) <= len(b_fp) else (b_fp, a_fp)
    inter = 0
    for gram, count in small.items():
        other = large.get(gram)
        if other is not None:
            inter += count if count < other else other
    if inter == 0:
        return 0.0
    dice = (2.0 * inter) / (a_total + b_total)
    damped = inter / (min(a_total, b_total) + 12)
    return dice if dice >= damped else damped


def _summarize_existing(container: loro.Container | None) -> _ChildSummary:
    if isinstance(container, loro.LoroText):
        segments = tuple(_read_text_nodes(container))
        text = container.to_string()
        fp = _shingles(text)
        exact_key: object = ("text", tuple(_hashable_node(seg) for seg in segments))
        return _ChildSummary("text", segments, None, exact_key, text, fp, sum(fp.values()))
    if isinstance(container, loro.LoroMap):
        node_name = _map_get_value(container, "nodeName")
        kind = node_name if isinstance(node_name, str) and node_name else ""
        try:
            node = _read_map_node(container)
        except ValidationError:
            return _ChildSummary(kind, None, None, None, "", Counter(), 0)
        text = _node_text(node)
        fp = _shingles(text)
        return _ChildSummary(kind, None, node, ("node", _hashable_node(node)), text, fp, sum(fp.values()))
    return _ChildSummary("", None, None, None, "", Counter(), 0)


def _summarize_slot(slot: _ChildSlot) -> _ChildSummary:
    if isinstance(slot, _TextRun):
        fp = _shingles(slot.text)
        exact_key: object = ("text", tuple(_hashable_node(seg) for seg in slot.segments))
        return _ChildSummary("text", slot.segments, None, exact_key, slot.text, fp, sum(fp.values()))
    text = _node_text(slot.node)
    fp = _shingles(text)
    return _ChildSummary(
        slot.node.type, None, slot.node, ("node", _hashable_node(slot.node)), text, fp, sum(fp.values())
    )


def _summaries_equal(old: _ChildSummary, new: _ChildSummary) -> bool:
    if old.kind != new.kind or not old.kind:
        return False
    if old.kind == "text":
        return old.segments is not None and old.segments == new.segments
    return old.node is not None and old.node == new.node


def _wiki_ref_score(old_node: DocumentNode, new_node: DocumentNode) -> int:
    old_eid = old_node.attr("entityId")
    new_eid = new_node.attr("entityId")
    if isinstance(old_eid, str) and old_eid and isinstance(new_eid, str) and new_eid:
        return 9_000 if old_eid == new_eid else 0
    old_target = str(old_node.attr("target") or "")
    new_target = str(new_node.attr("target") or "")
    if old_target and old_target.casefold() == new_target.casefold():
        return 8_500
    old_label = "".join(child.text or "" for child in old_node.content)
    new_label = "".join(child.text or "" for child in new_node.content)
    if not old_label or not new_label:
        return 0
    old_fp, new_fp = _shingles(old_label), _shingles(new_label)
    sim = _shingle_similarity(old_label, old_fp, sum(old_fp.values()), new_label, new_fp, sum(new_fp.values()))
    return int(sim * 8_000) if sim >= _MIN_MATCH_SIMILARITY else 0


def _pair_score(old: _ChildSummary, new: _ChildSummary) -> int:
    if old.kind != new.kind or not old.kind:
        return 0
    if _summaries_equal(old, new):
        return _EXACT_SCORE_BASE + min(_EXACT_LEN_BONUS_MAX, len(new.text) // 20)
    if new.kind == "wikiReference" and old.node is not None and new.node is not None:
        return _wiki_ref_score(old.node, new.node)
    if old.text and old.text == new.text:
        return _SAME_TEXT_SCORE
    if not old.text and not new.text:
        return 7_000 if old.node is not None and new.node is not None else 0
    if not old.text or not new.text:
        return 0
    sim = _shingle_similarity(old.text, old.shingles, old.shingle_total, new.text, new.shingles, new.shingle_total)
    if sim < _MIN_MATCH_SIMILARITY:
        return 0
    score = int(sim * _SIMILAR_SCORE_SCALE)
    if old.node is not None and new.node is not None and old.node.attrs == new.node.attrs:
        score += _SAME_ATTRS_BONUS
    return min(score, _SAME_TEXT_SCORE - 1)


def _exact_lcs_hunt_szymanski(
    old_items: Sequence[_ChildSummary],
    positions_by_key: Mapping[object, list[int]],
) -> list[tuple[int, int]]:
    tails: list[int] = []
    tail_nodes: list[int] = []
    prev_node: list[int] = []
    node_pairs: list[tuple[int, int]] = []
    for i, old_item in enumerate(old_items):
        js = positions_by_key.get(old_item.exact_key)
        if not js:
            continue
        for j in js:
            pos = bisect_left(tails, j)
            node_idx = len(node_pairs)
            node_pairs.append((i, j))
            prev_node.append(tail_nodes[pos - 1] if pos > 0 else -1)
            if pos == len(tails):
                tails.append(j)
                tail_nodes.append(node_idx)
            else:
                tails[pos] = j
                tail_nodes[pos] = node_idx
    if not tail_nodes:
        return []
    result: list[tuple[int, int]] = []
    cur = tail_nodes[-1]
    while cur >= 0:
        result.append(node_pairs[cur])
        cur = prev_node[cur]
    result.reverse()
    return result


def _exact_lcs(old_items: Sequence[_ChildSummary], new_items: Sequence[_ChildSummary]) -> list[tuple[int, int]]:
    positions_by_key: dict[object, list[int]] = {}
    for j in range(len(new_items) - 1, -1, -1):
        key = new_items[j].exact_key
        if key is not None:
            positions_by_key.setdefault(key, []).append(j)
    total_pairs = sum(len(positions_by_key.get(item.exact_key, ())) for item in old_items if item.exact_key is not None)
    if total_pairs == 0:
        return []
    if total_pairs <= _HUNT_SZYMANSKI_PAIR_LIMIT:
        return _exact_lcs_hunt_szymanski(old_items, positions_by_key)
    old_keys = [
        item.exact_key if item.exact_key is not None else ("old_unmatched", i) for i, item in enumerate(old_items)
    ]
    new_keys = [
        item.exact_key if item.exact_key is not None else ("new_unmatched", j) for j, item in enumerate(new_items)
    ]
    pairs: list[tuple[int, int]] = []
    for block in SequenceMatcher(None, old_keys, new_keys, autojunk=False).get_matching_blocks():
        for offset in range(block.size):
            pairs.append((block.a + offset, block.b + offset))
    return pairs


def _backtrack_dp(
    choice_rows: Sequence[Sequence[int]],
    j_los: Sequence[int],
    j_his: Sequence[int],
    m: int,
    n: int,
) -> list[tuple[int, int]]:
    pairs: list[tuple[int, int]] = []
    i, j = m, n
    while i > 0 and j > 0:
        if j < j_los[i]:
            break
        if j > j_his[i]:
            j = j_his[i]
        choice = choice_rows[i][j - j_los[i]]
        if choice == 2:
            pairs.append((i - 1, j - 1))
            i -= 1
            j -= 1
        elif choice == 1:
            j -= 1
        else:
            i -= 1
    pairs.reverse()
    return pairs


def _prev_dp_score(prev_dp: Sequence[int], prev_lo: int, prev_hi: int, j: int) -> int:
    if j < prev_lo:
        return 0
    if j > prev_hi:
        return prev_dp[-1]
    return prev_dp[j - prev_lo]


def _align_weighted_dp(
    old_items: Sequence[_ChildSummary],
    new_items: Sequence[_ChildSummary],
    *,
    band: int,
) -> list[tuple[int, int]]:
    m, n = len(old_items), len(new_items)
    if m == 0 or n == 0:
        return []
    j_los: list[int] = [0]
    j_his: list[int] = [min(n, band)]
    dp_rows: list[list[int]] = [[0] * (j_his[0] + 1)]
    choice_rows: list[list[int]] = [[0] * (j_his[0] + 1)]

    for i in range(1, m + 1):
        center = (i * n) // m
        lo, hi = max(0, center - band), min(n, center + band)
        j_los.append(lo)
        j_his.append(hi)
        prev_lo, prev_hi, prev_dp = j_los[i - 1], j_his[i - 1], dp_rows[i - 1]
        old_item = old_items[i - 1]

        row_dp: list[int] = []
        row_choice: list[int] = []
        for j in range(lo, hi + 1):
            best = _prev_dp_score(prev_dp, prev_lo, prev_hi, j)
            choice = 0
            if j > lo and row_dp[-1] > best:
                best, choice = row_dp[-1], 1
            if j > 0:
                score = _pair_score(old_item, new_items[j - 1])
                if score > 0:
                    cand = _prev_dp_score(prev_dp, prev_lo, prev_hi, j - 1) + score
                    if cand > best:
                        best, choice = cand, 2
            row_dp.append(best)
            row_choice.append(choice)
        dp_rows.append(row_dp)
        choice_rows.append(row_choice)

    return _backtrack_dp(choice_rows, j_los, j_his, m, n)


def _align_children(
    old_items: Sequence[_ChildSummary],
    new_items: Sequence[_ChildSummary],
) -> list[tuple[int, int]]:
    m, n = len(old_items), len(new_items)
    if m == 0 or n == 0:
        return []
    if m * n <= _DP_FULL_CELL_LIMIT:
        return _align_weighted_dp(old_items, new_items, band=max(m, n))

    anchors = _exact_lcs(old_items, new_items)
    matched: list[tuple[int, int]] = []
    prev_old, prev_new = -1, -1
    for anc_old, anc_new in (*anchors, (m, n)):
        gap_old = old_items[prev_old + 1 : anc_old]
        gap_new = new_items[prev_new + 1 : anc_new]
        if gap_old and gap_new:
            gap_m, gap_n = len(gap_old), len(gap_new)
            gap_band = max(gap_m, gap_n) if gap_m * gap_n <= _DP_FULL_CELL_LIMIT else _DP_BAND_WIDTH
            for oi, nj in _align_weighted_dp(gap_old, gap_new, band=gap_band):
                matched.append((prev_old + 1 + oi, prev_new + 1 + nj))
        if anc_old < m and anc_new < n:
            matched.append((anc_old, anc_new))
        prev_old, prev_new = anc_old, anc_new
    return matched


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


def _sync_slot_in_place(container: loro.Container | None, slot: _ChildSlot) -> None:
    if isinstance(slot, _TextRun) and isinstance(container, loro.LoroText):
        _sync_text(container, slot)
    elif isinstance(slot, _NodeSlot) and isinstance(container, loro.LoroMap):
        _sync_map_node(container, slot.node)


def _apply_child_gaps(
    children_list: loro.LoroList,
    slots: Sequence[_ChildSlot],
    anchors: Sequence[tuple[int, int]],
) -> None:
    for idx in range(len(anchors) - 2, -1, -1):
        prev_old, prev_new = anchors[idx]
        next_old, next_new = anchors[idx + 1]
        pos = prev_old + 1
        del_count = next_old - pos
        if del_count > 0:
            children_list.delete(pos, del_count)
        for offset, slot in enumerate(slots[prev_new + 1 : next_new]):
            _insert_slot(children_list, pos + offset, slot)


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

    if prefix == old_end and prefix == new_end:
        return
    if prefix == old_end:
        for offset, slot in enumerate(slots[prefix:new_end]):
            _insert_slot(children_list, prefix + offset, slot)
        return
    if prefix == new_end:
        children_list.delete(prefix, old_end - prefix)
        return

    old_mid = [_summarize_existing(c) for c in existing[prefix:old_end]]
    new_mid = [_summarize_slot(s) for s in slots[prefix:new_end]]
    local_pairs = _align_children(old_mid, new_mid)

    for oi, nj in local_pairs:
        if not _summaries_equal(old_mid[oi], new_mid[nj]):
            _sync_slot_in_place(existing[prefix + oi], slots[prefix + nj])

    anchors = [(prefix - 1, prefix - 1), *((prefix + oi, prefix + nj) for oi, nj in local_pairs), (old_end, new_end)]
    _apply_child_gaps(children_list, slots, anchors)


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
