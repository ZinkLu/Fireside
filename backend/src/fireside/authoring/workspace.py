"""Read-only navigation and citation evidence for one authoring snapshot."""

from __future__ import annotations

import difflib
import json
import re
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Literal

from fireside_docs.body_images import extract_body_asset_ids
from fireside_kernel.errors import ValidationError
from fireside_kernel.text import normalize_name

from fireside.models.authoring import Citation, Proposal, Snapshot
from fireside.models.ids import AuthoringProposalId
from fireside.models.world import Entity, TreeNode, document_paths

UNFILED = "__unfiled__"
EXCERPT_CHARS = 200


def compact(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def limited_items[T](items: Iterable[T], chars: int) -> list[T]:
    """Take a complete prefix measured after JSON escaping."""
    result: list[T] = []
    for item in items:
        chars -= len(compact(item)) + 1
        if chars < 0:
            break
        result.append(item)
    return result


def fit_metadata(fields: dict[str, object], limit: int) -> dict[str, object]:
    """Keep navigable IDs first and disclose only complete metadata fields that fit."""
    if len(compact(fields)) <= limit:
        return fields
    result: dict[str, object] = {"truncated": True}
    for key, value in fields.items():
        if len(compact({**result, key: value})) <= limit:
            result[key] = value
    return result


def body_lines(entity: Entity) -> int:
    return entity.body_markdown.count("\n") + 1 if entity.body_markdown else 0


def outline(entity: Entity) -> list[dict[str, object]]:
    headings: list[dict[str, object]] = []
    for number, line in enumerate(entity.body_markdown.split("\n"), start=1):
        if re.match(r"^#{1,6}\s", line):
            headings.append({"line": number, "heading": clip(line, 100)})
            if len(headings) == 60:
                break
    return headings


def selection(body: str, text: str) -> dict[str, object]:
    start = body.find(text)
    occurrences = 0
    index = start
    while index >= 0:
        occurrences += 1
        index = body.find(text, index + 1)
    result: dict[str, object] = {"text": text[:2000], "occurrences": occurrences}
    if occurrences == 1:
        first = 1 + body.count("\n", 0, start)
        result.update(start_offset=start, end_offset=start + len(text), lines=[first, first + text.count("\n")])
    return result


def legacy_excerpt(entity: Entity) -> str:
    """Static fallback and legacy search_wiki/read_wiki excerpt serialization."""
    metadata = {
        "type": entity.doc_type,
        "aliases": entity.aliases,
        "summary": entity.summary,
        "attributes": entity.attributes,
    }
    return json.dumps(metadata, ensure_ascii=False, sort_keys=True) + "\nBody:\n" + entity.body_markdown


class WorkspaceView:
    """Resolve all tool reads against the workspace and proposal history captured at submission."""

    def __init__(
        self,
        snapshot: Snapshot,
        proposals: tuple[Proposal, ...] = (),
        *,
        archived: frozenset[AuthoringProposalId] = frozenset(),
        load_archived: Callable[[AuthoringProposalId], Awaitable[Proposal | None]] | None = None,
    ) -> None:
        self._archived = archived
        self._load_archived = load_archived
        self.snapshot = snapshot
        self.entities: dict[str, Entity] = {e.id: e for e in snapshot.entities}
        self.recent_proposals = proposals[-5:]
        self._proposals: dict[str, Proposal] = {p.id: p for p in proposals}
        tree = snapshot.world.file_tree
        self.folders: dict[str, TreeNode] = {n.id: n for n in tree if n.kind == "folder"}
        self.folder_paths = {i: "/".join(parts) for i, parts in document_paths(tree, kind="folder").items()}
        self.children: dict[str, list[str]] = defaultdict(list)
        self.parents: dict[str, str] = {}
        for node in tree:
            if node.kind == "file" and node.id not in self.entities:
                continue
            self.parents[node.id] = node.parent_id or ""
            self.children[node.parent_id or ""].append(node.id)
        missing = [i for i in self.entities if i not in self.parents]
        self.unfiled: str | None = None
        if missing:
            key = UNFILED
            while key in self.parents or key in self.entities or key in self.folder_paths.values():
                key += "_"
            self.unfiled = key
            self.folders[key] = TreeNode(id=key, name=UNFILED, kind="folder")
            self.folder_paths[key] = key
            self.children[""].append(key)
            self.children[key] = missing
            self.parents.update(dict.fromkeys(missing, key))
        self.doc_counts: Counter[str] = Counter()
        self.folder_counts: Counter[str] = Counter()
        for entries, counts in ((self.entities, self.doc_counts), (self.folders, self.folder_counts)):
            for entry in entries:
                parent = self.parents.get(entry)
                visited: set[str] = set()
                while parent and parent not in visited:
                    visited.add(parent)
                    counts[parent] += 1
                    parent = self.parents.get(parent)

    async def proposal(self, key: str) -> Proposal:
        found = self._proposals.get(key)
        proposal_id = AuthoringProposalId(key)
        if found is None and proposal_id in self._archived and self._load_archived is not None:
            found = await self._load_archived(proposal_id)
            if found is not None:
                self._proposals[key] = found
        if found is None:
            raise ValidationError("The proposal is outside this request's history.")
        return found

    def folder(self, ref: str) -> str:
        if ref in self.folders:
            return ref
        path = ref.strip("/").casefold()
        if not path:
            return ""
        for key, name in self.folder_paths.items():
            if name.casefold() == path:
                return key
        raise ValidationError("Unknown folder. Use list_folder to browse from the root.")

    def path(self, entity: Entity) -> str:
        parent = self.folder_paths.get(self.parents[entity.id], "")
        return f"{parent}/{entity.name}" if parent else entity.name

    def document(self, ref: str) -> Entity:
        if ref in self.entities:
            return self.entities[ref]
        key = normalize_name(ref.strip("/"))
        matches = [
            e
            for e in self.entities.values()
            if normalize_name(self.path(e)) == key or ("/" not in ref and normalize_name(e.name) == key)
        ]
        if len(matches) == 1:
            return matches[0]
        if matches:
            choices = [{"id": e.id, "path": clip(self.path(e), 100)} for e in matches[:5]]
            raise ValidationError("Ambiguous document. Use a candidate ID: " + compact(choices))
        raise ValidationError("This document is outside the workspace or its name was not found")

    def documents(self, doc_type: str, folder: str) -> Iterator[Entity]:
        parent = self.folder(folder)
        prefix = self.folder_paths[parent] + "/" if parent else ""
        for entity in self.entities.values():
            if (not doc_type or entity.doc_type == doc_type) and (not prefix or self.path(entity).startswith(prefix)):
                yield entity

    def folder_card(self, key: str) -> dict[str, object]:
        return {
            "id": key,
            "kind": "folder",
            "name": clip(self.folders[key].name, 100),
            "documents": self.doc_counts[key],
            "folders": self.folder_counts[key],
            **({"virtual": True} if key == self.unfiled else {}),
        }

    def card(self, entity: Entity) -> dict[str, object]:
        return {
            "id": entity.id,
            "name": clip(entity.name, 120),
            "type": clip(entity.doc_type, 64),
            "path": clip(self.path(entity), 240),
            "summary": clip(entity.summary, 80),
            "body_lines": body_lines(entity),
            "body_chars": len(entity.body_markdown),
            "has_image": bool(entity.avatar_ref or extract_body_asset_ids(entity.body_markdown)),
        }


def _merge_intervals(intervals: Iterable[tuple[int, int]]) -> list[tuple[int, int]]:
    ordered = sorted(intervals)
    if not ordered:
        return []
    merged: list[tuple[int, int]] = [ordered[0]]
    for start, end in ordered[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def _copy_coverage(coverage: dict[int, list[tuple[int, int]]]) -> dict[int, list[tuple[int, int]]]:
    return {line: list(spans) for line, spans in coverage.items()}


def _line_offsets(body: str) -> list[tuple[int, int, int]]:
    """Return (start_offset, end_offset, length) for each 1-based line in body."""
    lines = body.split("\n")
    offsets: list[tuple[int, int, int]] = []
    pos = 0
    last = len(lines) - 1
    for idx, text in enumerate(lines):
        end = pos + len(text) + (1 if idx < last else 0)
        offsets.append((pos, end, len(text)))
        pos = end
    return offsets


@dataclass(frozen=True)
class ReadRange:
    """One-based line numbers and zero-based, half-open columns in the base projection."""

    start_line: int
    start_column: int
    end_line: int
    end_column: int
    field: Literal["body", "attributes"] = "body"


@dataclass
class ReadEntry:
    citation: Citation
    ranges: list[ReadRange] = field(default_factory=list)


class ReadLedger:
    def __init__(self) -> None:
        self.entries: dict[str, ReadEntry] = {}
        self.headers_read: set[str] = set()
        self.docs_read: set[str] = set()
        self.seen_nodes: set[str] = set()
        self._body_coverage: dict[str, dict[int, list[tuple[int, int]]]] = {}
        self._base_body_coverage: dict[str, dict[int, list[tuple[int, int]]]] = {}

    def record(self, source: Citation, span: ReadRange | None = None) -> None:
        entry = self.entries.get(source.id)
        if entry is None:
            entry = ReadEntry(source.model_copy(update={"excerpt": source.excerpt[:EXCERPT_CHARS]}))
            self.entries[source.id] = entry
        elif not entry.citation.excerpt and source.excerpt:
            entry.citation = source.model_copy(update={"excerpt": source.excerpt[:EXCERPT_CHARS]})
        if span is not None:
            entry.ranges.append(span)

    def document(self, entity: Entity, text: str, span: ReadRange | None = None) -> None:
        if text or span is not None:
            self.record(Citation(id=entity.id, kind="entity", label=entity.name, excerpt=text[:EXCERPT_CHARS]), span)

    def citations(self, ids: tuple[str, ...]) -> tuple[Citation, ...]:
        allowed = set(ids)
        return tuple(e.citation for key, e in self.entries.items() if key in allowed or e.citation.kind == "web")

    def mark_seen(self, *node_ids: str) -> None:
        for node_id in node_ids:
            if node_id:
                self.seen_nodes.add(node_id)

    def has_seen(self, node_id: str) -> bool:
        return node_id in self.seen_nodes

    def mark_header_read(self, doc_key: str) -> None:
        self.headers_read.add(doc_key)
        self.docs_read.add(doc_key)

    def has_read_header(self, doc_key: str) -> bool:
        return doc_key in self.headers_read

    def has_read_document(self, doc_key: str) -> bool:
        return doc_key in self.docs_read

    def record_body_lines(
        self,
        doc_key: str,
        start_line: int,
        start_column: int,
        fragments: Sequence[str],
        *,
        is_base: bool = True,
    ) -> None:
        """Record 1-based line and column coverage disclosed to the model."""
        self.docs_read.add(doc_key)
        cov = self._body_coverage.setdefault(doc_key, {})
        base_cov = self._base_body_coverage.setdefault(doc_key, {}) if is_base else None
        for offset, fragment in enumerate(fragments):
            line_no = start_line + offset
            col_start = start_column if offset == 0 else 0
            span = (col_start, col_start + len(fragment))
            cov[line_no] = _merge_intervals([*cov.get(line_no, ()), span])
            if base_cov is not None:
                base_cov[line_no] = _merge_intervals([*base_cov.get(line_no, ()), span])

    def mark_all_read(self, doc_key: str, body: str, *, is_base: bool = False) -> None:
        """Mark the entire document body and header as read (e.g. newly created or rewritten)."""
        self.headers_read.add(doc_key)
        self.docs_read.add(doc_key)
        cov: dict[int, list[tuple[int, int]]] = {}
        if body:
            for line_no, text in enumerate(body.split("\n"), start=1):
                cov[line_no] = [(0, len(text))]
        self._body_coverage[doc_key] = cov
        if is_base:
            self._base_body_coverage[doc_key] = _copy_coverage(cov)

    def mark_lines_read(self, doc_key: str, body: str, start_line: int, end_line: int) -> None:
        """Mark an inclusive 1-based line window (e.g. echoed edit snippet) as fully read."""
        if not body:
            return
        lines = body.split("\n")
        cov = self._body_coverage.setdefault(doc_key, {})
        for line_no in range(max(1, start_line), min(len(lines), end_line) + 1):
            cov[line_no] = [(0, len(lines[line_no - 1]))]

    def unread_span(self, doc_key: str, body: str, start_offset: int, end_offset: int) -> tuple[int, int] | None:
        """Return (first_unread_line, last_unread_line) in [start_offset, end_offset), or None if covered."""
        if not body or start_offset >= end_offset:
            return None
        cov = self._body_coverage.get(doc_key, {})
        unread: list[int] = []
        for idx, (line_start, line_end, line_len) in enumerate(_line_offsets(body)):
            if end_offset <= line_start:
                break
            if start_offset >= line_end:
                continue
            line_no = idx + 1
            req_start = max(0, start_offset - line_start)
            req_end = min(line_len, end_offset - line_start)
            spans = cov.get(line_no, ())
            if req_start == req_end:
                covered = bool(spans)
            else:
                covered = any(a <= req_start and b >= req_end for a, b in spans)
            if not covered:
                unread.append(line_no)
        return (unread[0], unread[-1]) if unread else None

    def first_unread_line(self, doc_key: str, body: str) -> int | None:
        if not body:
            return None if doc_key in self.docs_read else 1
        span = self.unread_span(doc_key, body, 0, len(body))
        return span[0] if span is not None else None

    def shift_after_edit(
        self,
        doc_key: str,
        old_body: str,
        new_body: str,
        *,
        echoed_lines: tuple[int, int] | None = None,
    ) -> None:
        """Translate existing read coverage across an edit and mark newly written and echoed lines read."""
        old_lines = old_body.split("\n") if old_body else []
        new_lines = new_body.split("\n") if new_body else []
        old_cov = self._body_coverage.get(doc_key, {})
        new_cov: dict[int, list[tuple[int, int]]] = {}
        matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                for offset in range(i2 - i1):
                    prev = old_cov.get(i1 + offset + 1)
                    if prev:
                        new_cov[j1 + offset + 1] = list(prev)
            elif tag in ("replace", "insert"):
                for j in range(j1, j2):
                    new_cov[j + 1] = [(0, len(new_lines[j]))]
        self._body_coverage[doc_key] = new_cov
        if echoed_lines is not None:
            self.mark_lines_read(doc_key, new_body, echoed_lines[0], echoed_lines[1])

    def restore_base_coverage(self, doc_key: str) -> None:
        """Restore read coverage to what was read from the base projection after discard_changes."""
        base = self._base_body_coverage.get(doc_key)
        if base is not None:
            self._body_coverage[doc_key] = _copy_coverage(base)
        else:
            self._body_coverage.pop(doc_key, None)

    def discard_new_doc(self, doc_key: str) -> None:
        self._body_coverage.pop(doc_key, None)
        self._base_body_coverage.pop(doc_key, None)
        self.headers_read.discard(doc_key)
        self.docs_read.discard(doc_key)
        self.seen_nodes.discard(doc_key)

    def snapshot_coverage(self, doc_key: str) -> dict[int, list[tuple[int, int]]]:
        """Return a detached copy of a document's current read coverage for atomic multi-edit checks."""
        return _copy_coverage(self._body_coverage.get(doc_key, {}))

    def restore_coverage(self, doc_key: str, saved: dict[int, list[tuple[int, int]]]) -> None:
        self._body_coverage[doc_key] = saved
