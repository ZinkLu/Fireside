"""Read-only navigation and citation evidence for one authoring snapshot."""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable, Iterable, Iterator
from dataclasses import dataclass, field
from typing import Literal

from fireside_kernel.errors import ValidationError
from fireside_kernel.ids import AuthoringProposalId
from fireside_kernel.text import normalize_name
from fireside_world.domain.model import Entity, TreeNode
from fireside_world.domain.modules import document_paths

from fireside_authoring.domain.model import Citation, Proposal, Snapshot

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
        }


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
