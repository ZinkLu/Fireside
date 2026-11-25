"""Per-turn authoring staging area backed by isolated Loro forks and a virtual directory tree."""

from __future__ import annotations

import base64
import difflib
import re
import uuid
from collections import Counter, OrderedDict, defaultdict
from collections.abc import Awaitable, Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Literal, cast

from fireside_docs.domain.document import (
    DocumentLinkTarget,
    DocumentNode,
    LinkCatalog,
    bind_document_links,
    document_from_markdown,
    validate_document,
)
from fireside_docs.domain.fork import DocumentFork
from fireside_docs.domain.ports import StoredBody
from fireside_kernel.errors import ValidationError
from fireside_kernel.ids import AuthoringSessionId, EntityId, new_authoring_proposal_id
from fireside_kernel.text import normalize_name
from fireside_world.domain.doc_schemas import DocumentTypeSchema, RuleDocumentSchema
from fireside_world.domain.model import Entity, TreeNode
from fireside_world.domain.modules import document_paths
from pydantic import BaseModel, ConfigDict, JsonValue

from fireside_authoring.application.workspace import (
    UNFILED,
    ReadLedger,
    WorkspaceView,
    clip,
    compact,
    fit_metadata,
    limited_items,
)
from fireside_authoring.domain.model import (
    AuthoringTarget,
    BeforeState,
    Citation,
    Operation,
    Proposal,
    Snapshot,
)

BodyLoader = Callable[[EntityId], Awaitable[StoredBody | None]]

_LINE_PREFIX_RE = re.compile(r"(?m)^\s*\d+\t")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")


class TextEdit(BaseModel):
    """One anchored text replacement inside a document."""

    model_config = ConfigDict(extra="forbid")
    old_string: str
    new_string: str
    replace_all: bool = False


class TreeOperationInput(BaseModel):
    """One intent-level directory tree operation."""

    model_config = ConfigDict(extra="forbid")
    op: Literal["create_folder", "move", "rename_folder", "delete_folder"]
    name: str | None = None
    parent: str | None = None
    items: list[str] | None = None
    to: str | None = None
    before: str | None = None
    folder: str | None = None


@dataclass(frozen=True, kw_only=True)
class StagingLimits:
    max_write_calls: int = 30
    max_documents: int = 30
    max_created: int = 10
    max_staged_chars: int = 150_000
    max_tree_ops: int = 200
    max_single_write_chars: int = 8_000
    max_edits_per_call: int = 20
    max_body_update_bytes: int = 1_048_576
    warn_failures: int = 3
    lock_failures: int = 5
    max_clean_forks: int = 30


@dataclass
class StagedBody:
    entity_id: EntityId
    fork: DocumentFork | None
    base_frontiers: bytes
    base_markdown: str
    current_markdown: str
    dirty: bool = False
    version: int = 0
    linked_temp_ids: set[str] = field(default_factory=set)


@dataclass
class StagedFields:
    name: str | None = None
    doc_type: str | None = None
    summary: str | None = None
    aliases: tuple[str, ...] | None = None
    attributes: dict[str, JsonValue] | None = None

    def is_empty(self) -> bool:
        return (
            self.name is None
            and self.doc_type is None
            and self.summary is None
            and self.aliases is None
            and self.attributes is None
        )


@dataclass
class StagedCreation:
    temp_id: str
    name: str
    doc_type: str
    summary: str
    aliases: tuple[str, ...]
    attributes: dict[str, JsonValue]
    folder_id: str | None
    fork: DocumentFork
    current_markdown: str
    version: int = 0
    linked_temp_ids: set[str] = field(default_factory=set)


@dataclass(frozen=True, kw_only=True)
class StagedDocument:
    """Unified view of an existing or newly created document with staged changes applied."""

    key: str
    is_new: bool
    staged: bool
    name: str
    doc_type: str
    summary: str
    aliases: tuple[str, ...]
    attributes: dict[str, JsonValue]
    body_markdown: str
    base_markdown: str
    path: str
    folder_parts: tuple[str, ...]
    base_entity: Entity | None = None

    @property
    def body_lines(self) -> int:
        return self.body_markdown.count("\n") + 1 if self.body_markdown else 0


@dataclass
class _TreeBatchState:
    nodes: list[TreeNode]
    folder_counter: int
    new_folders: dict[str, str]
    ledger: ReadLedger
    ops: list[dict[str, JsonValue]] = field(default_factory=list)
    created_folders: list[tuple[str, str]] = field(default_factory=list)
    depends_on: set[str] = field(default_factory=set)
    referenced_existing: set[str] = field(default_factory=set)
    affected_folders: list[str] = field(default_factory=list)

    def mark_affected(self, folder_id: str) -> None:
        if folder_id not in self.affected_folders:
            self.affected_folders.append(folder_id)

    def require_seen(self, node_id: str, error_msg: str) -> None:
        if not (self.ledger.has_seen(node_id) or node_id in self.new_folders):
            raise ValidationError(error_msg)
        if not node_id.startswith("new:") and node_id not in self.new_folders:
            self.referenced_existing.add(node_id)


@dataclass(frozen=True)
class _TreeIndex:
    folders: dict[str, TreeNode]
    folder_paths: dict[str, str]
    children: dict[str, list[str]]
    parents: dict[str, str]
    doc_counts: Counter[str]
    folder_counts: Counter[str]
    unfiled: str | None


def _encode_bytes(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _merge_patch(target: dict[str, JsonValue], patch: dict[str, JsonValue]) -> dict[str, JsonValue]:
    result = dict(target)
    for key, value in patch.items():
        if value is None:
            result.pop(key, None)
        elif isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge_patch(cast("dict[str, JsonValue]", result[key]), value)
        elif isinstance(value, dict):
            result[key] = _merge_patch({}, value)
        else:
            result[key] = value
    return result


def _validate_doc_name_and_aliases(name: str, aliases: Sequence[str]) -> tuple[str, tuple[str, ...]]:
    clean_name = name.strip()
    clean_aliases = tuple(a.strip() for a in aliases)
    surfaces = (clean_name, *clean_aliases)
    if not clean_name:
        raise ValidationError("Document name cannot be blank.")
    if any("\n" in s or "\r" in s for s in surfaces):
        raise ValidationError("Document names and aliases must fit on one line.")
    norms = {normalize_name(s) for s in surfaces}
    if len(norms) != len(surfaces) or any(not n or any(c in n for c in "[]|/\\") for n in norms):
        raise ValidationError("Each document name and alias must be a distinct valid link target.")
    return clean_name, clean_aliases


def _validate_attributes_schema(definition: DocumentTypeSchema, attributes: dict[str, JsonValue]) -> None:
    by_key = {prop.key: prop for prop in definition.properties}
    for key, value in attributes.items():
        prop = by_key.get(key)
        if prop is None:
            continue
        if not prop.accepts(value):
            raise ValidationError(
                f'Attribute "{key}" expects type "{prop.kind}" for document type "{definition.key}".',
                {"attribute": key, "expected_kind": prop.kind},
            )
        if prop.kind == "select" and prop.options and value not in prop.options:
            raise ValidationError(
                f'Attribute "{key}" must be one of {list(prop.options)}.',
                {"attribute": key, "options": list(prop.options)},
            )


def _validate_folder_name(name: str) -> str:
    clean = name.strip()
    if not clean or clean in (".", "..") or "/" in clean or "\\" in clean:
        raise ValidationError("Folder name must be non-empty and cannot contain path separators.")
    return clean


def _extract_wiki_links(node: DocumentNode) -> tuple[set[str], list[str]]:
    """Return (referenced_temp_ids, unresolved_targets) from a bound DocumentNode AST."""
    temp_ids: set[str] = set()
    unresolved: list[str] = []

    def walk(current: DocumentNode) -> None:
        if current.type == "wikiReference":
            entity_id = current.attr("entityId")
            target = str(current.attr("target", ""))
            if isinstance(entity_id, str) and entity_id:
                if entity_id.startswith("new:"):
                    temp_ids.add(entity_id)
            elif target and target not in unresolved:
                unresolved.append(target)
        for child in current.content:
            walk(child)

    walk(node)
    return temp_ids, unresolved


def _headings_with_lines(body: str) -> list[tuple[int, int, str]]:
    """Return (1-based line_no, level, exact_heading_line) outside fenced code blocks."""
    if not body:
        return []
    headings: list[tuple[int, int, str]] = []
    in_fence = False
    fence_char = ""
    fence_len = 0
    for idx, line in enumerate(body.split("\n"), start=1):
        fence_match = _FENCE_RE.match(line)
        if fence_match:
            marker = fence_match.group(1)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
                continue
            if marker[0] == fence_char and len(marker) >= fence_len and line.strip() == marker:
                in_fence = False
                continue
        if in_fence:
            continue
        match = _HEADING_RE.match(line)
        if match:
            headings.append((idx, len(match.group(1)), line.rstrip()))
    return headings


def _join_blocks(*parts: str) -> str:
    non_empty = [p.strip("\n") for p in parts if p.strip("\n")]
    return "\n\n".join(non_empty)


def _score_candidate(chunk_norm: str, needle_norm: str, needle_fold: str) -> float:
    chunk_fold = chunk_norm.casefold()
    if needle_norm == chunk_norm:
        return 0.99
    if needle_fold == chunk_fold:
        return 0.95
    if needle_fold in chunk_fold:
        return 0.85
    return difflib.SequenceMatcher(None, needle_fold, chunk_fold).ratio()


def _pick_non_overlapping(scored: list[tuple[float, int, int, int, str]], limit: int) -> list[tuple[int, int, str]]:
    scored.sort(key=lambda item: (-item[0], item[1], item[2]))
    picked: list[tuple[int, int, str]] = []
    used_ranges: list[tuple[int, int]] = []
    for _, _, start_line, end_line, snippet in scored:
        if any(not (end_line < s or start_line > e) for s, e in used_ranges):
            continue
        picked.append((start_line, end_line, snippet))
        used_ranges.append((start_line, end_line))
        if len(picked) == limit:
            break
    return picked


def _find_closest_matches(body: str, needle: str, *, limit: int = 3) -> list[tuple[int, int, str]]:
    """Find up to `limit` closest candidate line windows for a failed old_string match."""
    if not body or not needle:
        return []
    lines = body.split("\n")
    needle_norm = _normalize_ws(needle)
    needle_fold = needle_norm.casefold()
    if not needle_fold:
        return []
    window = max(1, min(len(lines), needle.count("\n") + 1, 20))
    scored: list[tuple[float, int, int, int, str]] = []
    for win in sorted({window, max(1, window - 1), min(len(lines), window + 1)}):
        for i in range(0, len(lines) - win + 1):
            if win > 1 and (not lines[i].strip() or not lines[i + win - 1].strip()):
                continue
            chunk = "\n".join(lines[i : i + win])
            chunk_norm = _normalize_ws(chunk)
            if not chunk_norm:
                continue
            ratio = _score_candidate(chunk_norm, needle_norm, needle_fold)
            if ratio >= 0.35:
                scored.append((ratio, abs(win - window), i + 1, i + win, clip(chunk, 180)))
    return _pick_non_overlapping(scored, limit)


def _normalization_notice(written: str, canonical: str) -> str | None:
    if written.strip("\n") == canonical.strip("\n"):
        return None
    before_lines = written.strip("\n").split("\n")
    after_lines = canonical.strip("\n").split("\n")
    for b, a in zip(before_lines, after_lines, strict=False):
        if b != a:
            if len(b) <= 80 and len(a) <= 80:
                return f'[normalized] "{b}" was written as "{a}" in canonical Markdown.'
            break
    return "[normalized] Canonical Markdown adjusted formatting in the edited lines."


def _edit_notices(written: str, canonical: str, unresolved: Sequence[str]) -> list[str]:
    notices: list[str] = []
    if norm_notice := _normalization_notice(written, canonical):
        notices.append(norm_notice)
    for link in unresolved[:5]:
        notices.append(f"[links] [[{link}]] does not match any document and will stay unresolved.")
    return notices


def _changed_line_window(old_md: str, new_md: str) -> tuple[int, int]:
    """Return an inclusive 1-based line window covering the modified lines with 2 lines of context."""
    new_lines: list[str] = new_md.split("\n") if new_md else []
    if not new_lines:
        return (1, 0)
    old_lines: list[str] = old_md.split("\n") if old_md else []
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    changed_starts: list[int] = []
    changed_ends: list[int] = []
    for tag, _i1, _i2, j1, j2 in matcher.get_opcodes():
        if tag != "equal":
            changed_starts.append(j1 + 1)
            changed_ends.append(max(j1 + 1, j2))
    if not changed_starts:
        return (1, min(len(new_lines), 10))
    start = max(1, min(changed_starts) - 2)
    end = min(len(new_lines), max(changed_ends) + 2)
    return (start, end)


def _format_edit_echo(
    header: str,
    new_md: str,
    window: tuple[int, int],
    notices: Sequence[str],
    page_limit: int,
) -> tuple[str, tuple[int, int] | None]:
    """Format a bounded numbered-line echo and return (echo_text, actually_echoed_lines)."""
    lines: list[str] = new_md.split("\n") if new_md else []
    footer_lines = [n for n in notices if n]
    footer_text = "\n" + "\n".join(footer_lines) if footer_lines else ""
    if not lines or window[1] < window[0]:
        text = header + footer_text
        return (text[:page_limit], None)
    start, end = max(1, window[0]), min(len(lines), window[1])
    range_header = f"Lines {start}–{end} of {len(lines)} now read:"
    prefix_parts = [header, range_header]
    fixed_len = len("\n".join(prefix_parts)) + len(footer_text) + 32
    room = max(0, page_limit - fixed_len)
    body_rows: list[str] = []
    echoed_end = start - 1
    for line_no in range(start, end + 1):
        row = f"{line_no}\t{lines[line_no - 1]}"
        cost = len(row) + 1
        if body_rows and cost > room:
            body_rows.append("…")
            break
        if cost > room:
            max_content = max(1, room - len(f"{line_no}\t") - 2)
            body_rows.append(f"{line_no}\t{clip(lines[line_no - 1], max_content)}")
            echoed_end = line_no
            break
        body_rows.append(row)
        room -= cost
        echoed_end = line_no
    full = "\n".join([*prefix_parts, *body_rows]) + footer_text
    if len(full) > page_limit:
        full = full[: page_limit - 1] + "…"
    echoed = (start, echoed_end) if echoed_end >= start else None
    return full, echoed


def outline_from_markdown(body: str) -> list[dict[str, object]]:
    headings: list[dict[str, object]] = []
    for line_no, _level, text in _headings_with_lines(body):
        headings.append({"line": line_no, "heading": clip(text, 100)})
        if len(headings) == 60:
            break
    return headings


_FIELDS_BY_ACTION = {
    "create_entity": {"name", "body_markdown", "doc_type", "summary", "attributes", "aliases"},
    "update_entity": {"entity_id", "name", "body_markdown", "doc_type", "summary", "attributes", "aliases"},
    "update_world": {"name", "description"},
    "update_module": {"name", "description"},
    "replace_tree": {"file_tree"},
}


def _validate_one_operation(snapshot: Snapshot, document_ids: set[EntityId], op: Operation) -> None:
    fields = set(op.model_dump(exclude_none=True)) - {"action", "before", "merge_status", "conflict"}
    if unused := fields - _FIELDS_BY_ACTION[op.action]:
        raise ValidationError("Unexpected fields for this operation", {"action": op.action, "fields": sorted(unused)})
    if op.name is not None and not op.name.strip():
        raise ValidationError("A name cannot be blank")
    if op.action == "create_entity" and not op.name:
        raise ValidationError("A new document needs a name")
    if op.action == "update_entity":
        if op.entity_id not in document_ids:
            raise ValidationError("The document is outside the current workspace")
        if fields == {"entity_id"}:
            raise ValidationError("The document edit is empty")
    if op.action == "replace_tree" and op.file_tree is None:
        raise ValidationError("A tree edit requires file_tree")
    if op.action in ("update_world", "update_module"):
        expected = "update_module" if snapshot.module else "update_world"
        if op.action != expected or (op.name is None and op.description is None):
            raise ValidationError("Invalid workspace metadata edit")


def _validate_compiled_operations(snapshot: Snapshot, operations: tuple[Operation, ...]) -> None:
    if len(operations) > 30:
        raise ValidationError("A proposal can contain at most 30 operations.")
    document_ids = {doc.id for doc in snapshot.entities}
    for op in operations:
        _validate_one_operation(snapshot, document_ids, op)


class StagingArea:
    """Isolated per-reply staging area over Loro document forks and virtual workspace state."""

    def __init__(
        self,
        *,
        view: WorkspaceView,
        schema: RuleDocumentSchema,
        load_body: BodyLoader | None = None,
        reply_origin: str = "authoring:staging",
        limits: StagingLimits | None = None,
    ) -> None:
        self.view = view
        self.schema = schema
        self._load_body = load_body
        self.reply_origin = reply_origin
        self.limits = limits or StagingLimits()

        self.bodies: dict[EntityId, StagedBody] = {}
        self._clean_fork_order: OrderedDict[EntityId, None] = OrderedDict()
        self.fields: dict[EntityId, StagedFields] = {}
        self.creations: OrderedDict[str, StagedCreation] = OrderedDict()
        self._new_doc_counter = 0

        self.tree_nodes: list[TreeNode] = list(view.snapshot.world.file_tree)
        self._new_folder_counter = 0
        self.new_folder_real_ids: dict[str, str] = {}
        self.tree_ops: list[dict[str, JsonValue]] = []
        self.tree_depends_on: set[str] = set()
        self.tree_referenced_existing: set[str] = set()

        self.workspace_fields: dict[str, str] = {}

        self.write_calls = 0
        self.staged_chars = 0
        self._failures: dict[str, int] = defaultdict(int)
        self._locked_docs: set[str] = set()

    # ------------------------------------------------------------------
    # Virtual tree indexing and resolution
    # ------------------------------------------------------------------

    def _effective_name(self, doc_key: str) -> str:
        if doc_key in self.creations:
            return self.creations[doc_key].name
        entity = self.view.entities[doc_key]
        staged = self.fields.get(entity.id)
        return staged.name if staged and staged.name is not None else entity.name

    def _effective_doc_type(self, doc_key: str) -> str:
        if doc_key in self.creations:
            return self.creations[doc_key].doc_type
        entity = self.view.entities[doc_key]
        staged = self.fields.get(entity.id)
        return staged.doc_type if staged and staged.doc_type is not None else entity.doc_type

    def _effective_summary(self, doc_key: str) -> str:
        if doc_key in self.creations:
            return self.creations[doc_key].summary
        entity = self.view.entities[doc_key]
        staged = self.fields.get(entity.id)
        return staged.summary if staged and staged.summary is not None else entity.summary

    def _effective_aliases(self, doc_key: str) -> tuple[str, ...]:
        if doc_key in self.creations:
            return self.creations[doc_key].aliases
        entity = self.view.entities[doc_key]
        staged = self.fields.get(entity.id)
        return staged.aliases if staged and staged.aliases is not None else entity.aliases

    def _effective_attributes(self, doc_key: str) -> dict[str, JsonValue]:
        if doc_key in self.creations:
            return dict(self.creations[doc_key].attributes)
        entity = self.view.entities[doc_key]
        staged = self.fields.get(entity.id)
        return dict(staged.attributes) if staged and staged.attributes is not None else dict(entity.attributes)

    def _all_doc_keys(self) -> list[str]:
        return [*self.view.entities.keys(), *self.creations.keys()]

    def _tree_index(self, nodes: Sequence[TreeNode] | None = None) -> _TreeIndex:
        tree = tuple(self.tree_nodes if nodes is None else nodes)
        all_docs = set(self._all_doc_keys())
        folders: dict[str, TreeNode] = {n.id: n for n in tree if n.kind == "folder"}
        folder_paths = {i: "/".join(parts) for i, parts in document_paths(tree, kind="folder").items()}
        children: dict[str, list[str]] = defaultdict(list)
        parents: dict[str, str] = {}
        for node in tree:
            if node.kind == "file" and node.id not in all_docs:
                continue
            parents[node.id] = node.parent_id or ""
            children[node.parent_id or ""].append(node.id)
        missing = [doc_id for doc_id in self._all_doc_keys() if doc_id not in parents]
        unfiled: str | None = None
        if missing:
            key = UNFILED
            while key in parents or key in all_docs or key in folder_paths.values():
                key += "_"
            unfiled = key
            folders[key] = TreeNode(id=key, name=UNFILED, kind="folder")
            folder_paths[key] = key
            children[""].append(key)
            children[key] = missing
            parents.update(dict.fromkeys(missing, key))
        doc_counts: Counter[str] = Counter()
        folder_counts: Counter[str] = Counter()
        for entries, counts in ((all_docs, doc_counts), (folders, folder_counts)):
            for entry in entries:
                parent = parents.get(entry)
                visited: set[str] = set()
                while parent and parent not in visited:
                    visited.add(parent)
                    counts[parent] += 1
                    parent = parents.get(parent)
        return _TreeIndex(
            folders=folders,
            folder_paths=folder_paths,
            children=children,
            parents=parents,
            doc_counts=doc_counts,
            folder_counts=folder_counts,
            unfiled=unfiled,
        )

    def _folder_parts_of(self, doc_key: str, index: _TreeIndex | None = None) -> tuple[str, ...]:
        idx = index or self._tree_index()
        parent = idx.parents.get(doc_key, "")
        if not parent or parent == idx.unfiled:
            return ()
        path = idx.folder_paths.get(parent, "")
        return tuple(path.split("/")) if path else ()

    def doc_path(self, doc_key: str, index: _TreeIndex | None = None) -> str:
        idx = index or self._tree_index()
        parent = idx.parents.get(doc_key, "")
        folder_path = idx.folder_paths.get(parent, "")
        name = self._effective_name(doc_key)
        return f"{folder_path}/{name}" if folder_path else name

    def folder_card(self, folder_id: str, index: _TreeIndex | None = None) -> dict[str, object]:
        idx = index or self._tree_index()
        return {
            "id": folder_id,
            "kind": "folder",
            "name": clip(idx.folders[folder_id].name, 100),
            "documents": idx.doc_counts[folder_id],
            "folders": idx.folder_counts[folder_id],
            **({"virtual": True} if folder_id == idx.unfiled else {}),
        }

    def document_card(self, doc: StagedDocument) -> dict[str, object]:
        return {
            "id": doc.key,
            "name": clip(doc.name, 120),
            "type": clip(doc.doc_type, 64),
            "path": clip(doc.path, 240),
            "summary": clip(doc.summary, 80),
            "body_lines": doc.body_lines,
            "body_chars": len(doc.body_markdown),
            **({"staged": True} if doc.staged else {}),
        }

    def resolve_folder(self, ref: str, *, allow_unfiled: bool = True, index: _TreeIndex | None = None) -> str:
        idx = index or self._tree_index()
        if ref in idx.folders:
            if not allow_unfiled and ref == idx.unfiled:
                raise ValidationError("Cannot target the virtual __unfiled__ folder.")
            return ref
        path = ref.strip("/").casefold()
        if not path:
            return ""
        for key, name in idx.folder_paths.items():
            if name.casefold() == path:
                if not allow_unfiled and key == idx.unfiled:
                    raise ValidationError("Cannot target the virtual __unfiled__ folder.")
                return key
        raise ValidationError("Unknown folder. Use list_folder to browse from the root.")

    def resolve_document_key(self, ref: str, *, index: _TreeIndex | None = None) -> str:
        cleaned = ref.removeprefix("doc:") if ref.startswith("doc:") else ref
        if cleaned in self.creations:
            return cleaned
        if cleaned in self.view.entities:
            return cleaned
        idx = index or self._tree_index()
        key = normalize_name(cleaned.strip("/"))
        matches: list[str] = []
        for doc_key in self._all_doc_keys():
            name = self._effective_name(doc_key)
            path = self.doc_path(doc_key, idx)
            if normalize_name(path) == key or ("/" not in cleaned and normalize_name(name) == key):
                matches.append(doc_key)
        if len(matches) == 1:
            return matches[0]
        if matches:
            choices = [{"id": k, "path": clip(self.doc_path(k, idx), 100)} for k in matches[:5]]
            raise ValidationError("Ambiguous document. Use a candidate ID: " + compact(choices))
        raise ValidationError("This document is outside the workspace or its name was not found")

    def link_catalog(self) -> LinkCatalog:
        idx = self._tree_index()
        targets: list[DocumentLinkTarget] = []
        for doc_key in self._all_doc_keys():
            targets.append(
                DocumentLinkTarget(
                    entity_id=doc_key,
                    name=self._effective_name(doc_key),
                    folder=self._folder_parts_of(doc_key, idx),
                    aliases=self._effective_aliases(doc_key),
                )
            )
        return LinkCatalog(targets)

    # ------------------------------------------------------------------
    # Loro fork management
    # ------------------------------------------------------------------

    async def _ensure_body(self, entity_id: EntityId) -> StagedBody:
        existing = self.bodies.get(entity_id)
        if existing is not None:
            if existing.fork is None:
                # Rehydrate evicted clean fork at the exact recorded base frontiers.
                stored = await self._load_body(entity_id) if self._load_body is not None else None
                entity = self.view.entities[entity_id]
                catalog = self.link_catalog()
                fork = DocumentFork.from_stored(
                    stored.snapshot if stored else b"",
                    stored.updates if stored else (),
                    catalog=catalog,
                    markdown_fallback=entity.body_markdown,
                )
                existing.fork = fork
                self._touch_clean_fork(entity_id)
            elif not existing.dirty:
                self._touch_clean_fork(entity_id)
            return existing

        entity = self.view.entities[entity_id]
        stored = await self._load_body(entity_id) if self._load_body is not None else None
        catalog = self.link_catalog()
        fork = DocumentFork.from_stored(
            stored.snapshot if stored else b"",
            stored.updates if stored else (),
            catalog=catalog,
            markdown_fallback=entity.body_markdown,
        )
        staged = StagedBody(
            entity_id=entity_id,
            fork=fork,
            base_frontiers=fork.base_frontiers,
            base_markdown=fork.base_markdown,
            current_markdown=fork.base_markdown,
        )
        self.bodies[entity_id] = staged
        self._touch_clean_fork(entity_id)
        return staged

    def _touch_clean_fork(self, entity_id: EntityId) -> None:
        self._clean_fork_order.pop(entity_id, None)
        self._clean_fork_order[entity_id] = None
        while len(self._clean_fork_order) > self.limits.max_clean_forks:
            oldest, _ = self._clean_fork_order.popitem(last=False)
            body = self.bodies.get(oldest)
            if body is not None and not body.dirty:
                body.fork = None

    def _is_doc_dirty(self, doc_key: str) -> bool:
        if doc_key in self.creations:
            return True
        entity_id = EntityId(doc_key)
        body = self.bodies.get(entity_id)
        fields = self.fields.get(entity_id)
        return bool((body and body.dirty) or (fields and not fields.is_empty()))

    def _build_document(self, doc_key: str, *, index: _TreeIndex | None = None) -> StagedDocument:
        idx = index or self._tree_index()
        if doc_key in self.creations:
            created = self.creations[doc_key]
            return StagedDocument(
                key=created.temp_id,
                is_new=True,
                staged=True,
                name=created.name,
                doc_type=created.doc_type,
                summary=created.summary,
                aliases=created.aliases,
                attributes=dict(created.attributes),
                body_markdown=created.current_markdown,
                base_markdown="",
                path=self.doc_path(created.temp_id, idx),
                folder_parts=self._folder_parts_of(created.temp_id, idx),
            )
        entity = self.view.entities[doc_key]
        body = self.bodies.get(entity.id)
        fields = self.fields.get(entity.id)
        current_md = body.current_markdown if body is not None else entity.body_markdown
        base_md = body.base_markdown if body is not None else entity.body_markdown
        staged = bool((body and body.dirty) or (fields and not fields.is_empty()))
        return StagedDocument(
            key=entity.id,
            is_new=False,
            staged=staged,
            name=self._effective_name(entity.id),
            doc_type=self._effective_doc_type(entity.id),
            summary=self._effective_summary(entity.id),
            aliases=self._effective_aliases(entity.id),
            attributes=self._effective_attributes(entity.id),
            body_markdown=current_md,
            base_markdown=base_md,
            path=self.doc_path(entity.id, idx),
            folder_parts=self._folder_parts_of(entity.id, idx),
            base_entity=entity,
        )

    async def load_document(self, ref: str) -> StagedDocument:
        """Resolve a document and ensure its Loro fork is initialized before reading or editing."""
        doc_key = self.resolve_document_key(ref)
        if doc_key not in self.creations:
            await self._ensure_body(EntityId(doc_key))
        return self._build_document(doc_key)

    def list_folder_children(self, folder: str = "") -> tuple[str, list[str], _TreeIndex]:
        idx = self._tree_index()
        resolved = self.resolve_folder(folder, allow_unfiled=True, index=idx)
        return resolved, list(idx.children.get(resolved, ())), idx

    def iter_documents(self, doc_type: str = "", folder: str = "") -> Iterator[StagedDocument]:
        idx = self._tree_index()
        parent = self.resolve_folder(folder, allow_unfiled=True, index=idx)
        prefix = idx.folder_paths[parent] + "/" if parent else ""
        for doc_key in self._all_doc_keys():
            doc = self._build_document(doc_key, index=idx)
            if (not doc_type or doc.doc_type == doc_type) and (not prefix or doc.path.startswith(prefix)):
                yield doc

    # ------------------------------------------------------------------
    # Guardrails & failure tracking
    # ------------------------------------------------------------------

    def _staged_operation_count(
        self,
        *,
        adding_existing_doc: EntityId | None = None,
        adding_creation: bool = False,
        adding_tree: bool = False,
        adding_workspace: bool = False,
    ) -> int:
        modified_existing = {eid for eid, body in self.bodies.items() if body.dirty} | {
            eid for eid, fld in self.fields.items() if not fld.is_empty()
        }
        if adding_existing_doc is not None:
            modified_existing.add(adding_existing_doc)
        total = len(self.creations) + int(adding_creation) + len(modified_existing)
        if self.tree_ops or adding_tree:
            total += 1
        if self.workspace_fields or adding_workspace:
            total += 1
        return total

    def _charge_write_call(self) -> None:
        """Consume one write call from the per-turn budget, including calls that later fail validation."""
        if self.write_calls >= self.limits.max_write_calls:
            raise ValidationError(
                f"Write call limit ({self.limits.max_write_calls}) reached for this reply. "
                "Call view_changes to inspect staged edits and finish your answer."
            )
        self.write_calls += 1

    def _begin_write(
        self,
        doc_key: str | None = None,
        *,
        adding_existing_doc: EntityId | None = None,
        adding_creation: bool = False,
        adding_tree: bool = False,
        adding_workspace: bool = False,
    ) -> None:
        if doc_key is not None and doc_key in self._locked_docs:
            raise ValidationError(
                f'Writes to "{self._effective_name(doc_key)}" are locked after '
                f"{self.limits.lock_failures} consecutive failures. Call view_changes or discard_changes."
            )
        if adding_creation and len(self.creations) >= self.limits.max_created:
            raise ValidationError(f"Creation limit ({self.limits.max_created} new documents per reply) reached.")
        max_ops = min(self.limits.max_documents, 30)
        if (
            self._staged_operation_count(
                adding_existing_doc=adding_existing_doc,
                adding_creation=adding_creation,
                adding_tree=adding_tree,
                adding_workspace=adding_workspace,
            )
            > max_ops
        ):
            raise ValidationError(
                f"Staged change limit ({max_ops} operations per reply) reached. "
                "Finish with the current staged edits or discard_changes on unneeded documents."
            )

    def _record_failure(self, doc_key: str, exc: ValidationError) -> ValidationError:
        count = self._failures[doc_key] + 1
        self._failures[doc_key] = count
        if count >= self.limits.lock_failures:
            self._locked_docs.add(doc_key)
            return ValidationError(
                f"{exc.message}\nWrites to this document are now locked after "
                f"{count} consecutive failures. Call view_changes or discard_changes.",
                exc.details,
            )
        if count >= self.limits.warn_failures:
            return ValidationError(
                f"{exc.message}\nYou have failed {count} consecutive edits on this document. "
                "Call read_document and view_changes before retrying.",
                exc.details,
            )
        return exc

    def _record_success(self, doc_key: str) -> None:
        self._failures[doc_key] = 0

    def _check_staged_chars(self, additional: int) -> None:
        if self.staged_chars + additional > self.limits.max_staged_chars:
            raise ValidationError(
                f"Staged character budget ({self.limits.max_staged_chars:,} chars) exceeded. "
                "Finish with the current staged changes or discard_changes."
            )

    def _check_unique_name_in_folder(
        self,
        name: str,
        parent_id: str | None,
        *,
        exclude_doc_key: str | None = None,
        index: _TreeIndex | None = None,
    ) -> None:
        idx = index or self._tree_index()
        target_parent = parent_id or ""
        target_norm = normalize_name(name)
        for doc_key in self._all_doc_keys():
            if doc_key == exclude_doc_key:
                continue
            other_parent = idx.parents.get(doc_key, "")
            if other_parent == idx.unfiled:
                other_parent = ""
            if other_parent == target_parent and normalize_name(self._effective_name(doc_key)) == target_norm:
                raise ValidationError(
                    f'A document named "{name}" already exists in this folder (id={doc_key}).',
                    {"document_id": doc_key},
                )

    def _commit_body(
        self,
        doc: StagedDocument,
        step_trees: Sequence[DocumentNode],
        *,
        tool_name: str,
        written_md: str,
        added_chars: int,
    ) -> tuple[str, list[str]]:
        """Commit validated AST step(s) onto the fork, enforce delta size, and return (canonical_md, unresolved)."""
        catalog = self.link_catalog()
        fork: DocumentFork
        if doc.is_new:
            created = self.creations[doc.key]
            fork = created.fork
            previous_md = created.current_markdown
            previous_links = set(created.linked_temp_ids)
        else:
            body = self.bodies[EntityId(doc.key)]
            if body.fork is None:
                raise RuntimeError(f"Staged fork missing for document {doc.key}")
            fork = body.fork
            previous_md = body.current_markdown
            previous_links = set(body.linked_temp_ids)

        last_tree = step_trees[-1]
        for idx, tree in enumerate(step_trees, start=1):
            fork.commit_tree(tree, origin=self.reply_origin, message=f"{tool_name}:{doc.key}:{idx}")

        if not doc.is_new:
            delta = fork.export_delta()
            if len(delta) > self.limits.max_body_update_bytes:
                # Re-sync back to previous markdown so the rejected edit does not linger.
                prev_tree = bind_document_links(
                    document_from_markdown(previous_md), catalog, current_folder=doc.folder_parts
                )
                fork.commit_tree(prev_tree, origin=self.reply_origin, message=f"{tool_name}:rollback")
                raise ValidationError(
                    f'Staged delta for "{doc.name}" exceeded the {self.limits.max_body_update_bytes:,} byte limit.'
                )

        canonical_md = fork.project(catalog)
        linked_temps, unresolved = _extract_wiki_links(last_tree)
        if doc.is_new:
            created = self.creations[doc.key]
            prev_ver = created.version
            created.current_markdown = canonical_md
            created.version += 1
            created.linked_temp_ids = linked_temps
            try:
                self._validate_current_staging()
            except BaseException:
                prev_tree = bind_document_links(
                    document_from_markdown(previous_md), catalog, current_folder=doc.folder_parts
                )
                fork.commit_tree(prev_tree, origin=self.reply_origin, message=f"{tool_name}:rollback")
                created.current_markdown = previous_md
                created.version = prev_ver
                created.linked_temp_ids = previous_links
                raise
        else:
            body = self.bodies[EntityId(doc.key)]
            prev_dirty, prev_ver = body.dirty, body.version
            body.current_markdown = canonical_md
            body.dirty = canonical_md != body.base_markdown
            body.version += 1
            body.linked_temp_ids = linked_temps if body.dirty else previous_links
            try:
                self._validate_current_staging()
            except BaseException:
                prev_tree = bind_document_links(
                    document_from_markdown(previous_md), catalog, current_folder=doc.folder_parts
                )
                fork.commit_tree(prev_tree, origin=self.reply_origin, message=f"{tool_name}:rollback")
                body.current_markdown = previous_md
                body.dirty = prev_dirty
                body.version = prev_ver
                body.linked_temp_ids = previous_links
                raise
            if body.dirty:
                self._clean_fork_order.pop(EntityId(doc.key), None)
        self.staged_chars += added_chars
        return canonical_md, unresolved

    def _parse_and_bind(self, markdown: str, doc_folder: tuple[str, ...]) -> DocumentNode:
        catalog = self.link_catalog()
        tree = bind_document_links(document_from_markdown(markdown), catalog, current_folder=doc_folder)
        return validate_document(tree)

    # ------------------------------------------------------------------
    # Write tool implementations
    # ------------------------------------------------------------------

    def _validate_edit_batch(self, edits: Sequence[TextEdit]) -> int:
        total_added = 0
        for idx, item in enumerate(edits, start=1):
            prefix = f"Edit #{idx}: " if len(edits) > 1 else ""
            if not item.old_string:
                raise ValidationError(f"{prefix}old_string cannot be empty. Use insert_text to insert new content.")
            if item.old_string == item.new_string:
                raise ValidationError(f"{prefix}old_string and new_string are identical.")
            if len(item.new_string) > self.limits.max_single_write_chars:
                raise ValidationError(
                    f"{prefix}new_string exceeds {self.limits.max_single_write_chars:,} chars. "
                    "Split long additions using insert_text."
                )
            total_added += len(item.new_string)
        return total_added

    def _locate_edit_matches(self, doc: StagedDocument, working_md: str, item: TextEdit, prefix: str) -> list[int]:
        if _LINE_PREFIX_RE.search(item.old_string) and item.old_string not in working_md:
            raise ValidationError(
                f'{prefix}old_string appears to include line-number prefixes (e.g. "12\\t"). '
                "Copy the text verbatim from read_document output without line-number prefixes."
            )
        positions: list[int] = []
        pos = working_md.find(item.old_string)
        step_advance = len(item.old_string) if item.replace_all else 1
        while pos >= 0:
            positions.append(pos)
            pos = working_md.find(item.old_string, pos + step_advance)
        if not positions:
            candidates = _find_closest_matches(working_md, item.old_string)
            lines_msg = [f'{prefix}old_string not found in "{doc.name}".']
            if candidates:
                lines_msg.append("Closest matches:")
                for start_l, end_l, snippet in candidates:
                    span_label = f"Line {start_l}" if start_l == end_l else f"Lines {start_l}–{end_l}"
                    lines_msg.append(f"  {span_label}: {snippet}")
            lines_msg.append("Copy the text exactly from read_document output, without line-number prefixes.")
            raise ValidationError("\n".join(lines_msg))
        if len(positions) > 1 and not item.replace_all:
            match_lines = [1 + working_md.count("\n", 0, p) for p in positions]
            listed = ", ".join(str(n) for n in match_lines[:10])
            raise ValidationError(
                f"{prefix}old_string matches {len(positions)} places (lines {listed}). "
                "Add surrounding context to make it unique, or set replace_all=true."
            )
        return positions

    def _apply_edit_step(
        self, doc: StagedDocument, working_md: str, item: TextEdit, prefix: str, ledger: ReadLedger
    ) -> tuple[str, int, int, int]:
        positions = self._locate_edit_matches(doc, working_md, item, prefix)
        if not doc.is_new:
            for match_start in positions:
                unread = ledger.unread_span(doc.key, working_md, match_start, match_start + len(item.old_string))
                if unread is not None:
                    u_start, u_end = unread
                    raise ValidationError(
                        f'{prefix}Lines {u_start}–{u_end} of "{doc.name}" have not been read in this reply. '
                        f'Call read_document(doc="{doc.key}", start_line={u_start}) first.'
                    )
        next_md = (
            working_md.replace(item.old_string, item.new_string)
            if item.replace_all
            else working_md.replace(item.old_string, item.new_string, 1)
        )
        count = len(positions) if item.replace_all else 1
        ledger.shift_after_edit(doc.key, working_md, next_md)
        return next_md, count, count * len(item.new_string), count * len(item.old_string)

    async def edit_document(
        self,
        doc_ref: str,
        edits: Sequence[TextEdit],
        *,
        ledger: ReadLedger,
        page_limit: int,
    ) -> str:
        self._charge_write_call()
        if not edits or len(edits) > self.limits.max_edits_per_call:
            raise ValidationError(f"Provide between 1 and {self.limits.max_edits_per_call} edits.")
        doc = await self.load_document(doc_ref)
        self._begin_write(doc.key, adding_existing_doc=None if doc.is_new else EntityId(doc.key))

        try:
            self._check_staged_chars(self._validate_edit_batch(edits))
            working_md = doc.body_markdown
            saved_cov = ledger.snapshot_coverage(doc.key)
            step_markdowns: list[str] = []
            replacements = added_chars = removed_chars = 0
            try:
                for idx, item in enumerate(edits, start=1):
                    prefix = f"Edit #{idx}: " if len(edits) > 1 else ""
                    working_md, count, added, removed = self._apply_edit_step(doc, working_md, item, prefix, ledger)
                    replacements += count
                    added_chars += added
                    removed_chars += removed
                    step_markdowns.append(working_md)
                step_trees = [self._parse_and_bind(md, doc.folder_parts) for md in step_markdowns]
            except BaseException:
                ledger.restore_coverage(doc.key, saved_cov)
                raise

            canonical_md, unresolved = self._commit_body(
                doc, step_trees, tool_name="edit_document", written_md=working_md, added_chars=added_chars
            )
            window = _changed_line_window(doc.body_markdown, canonical_md)
            notices = _edit_notices(working_md, canonical_md, unresolved)
            plural = "replacement" if replacements == 1 else "replacements"
            header = (
                f'Staged edit to "{clip(doc.name, 80)}" ({clip(doc.path, 120)}). '
                f"{replacements} {plural}, +{added_chars}/-{removed_chars} chars."
            )
            echo, echoed = _format_edit_echo(header, canonical_md, window, notices, page_limit)
            ledger.restore_coverage(doc.key, saved_cov)
            ledger.shift_after_edit(doc.key, doc.body_markdown, canonical_md, echoed_lines=echoed)
            self._record_success(doc.key)
            return echo
        except ValidationError as exc:
            raise self._record_failure(doc.key, exc) from exc

    async def insert_text(
        self,
        doc_ref: str,
        text: str,
        position: str,
        *,
        ledger: ReadLedger,
        page_limit: int,
    ) -> str:
        self._charge_write_call()
        doc = await self.load_document(doc_ref)
        self._begin_write(doc.key, adding_existing_doc=None if doc.is_new else EntityId(doc.key))

        try:
            if not text.strip():
                raise ValidationError("Inserted text cannot be empty.")
            if len(text) > self.limits.max_single_write_chars:
                raise ValidationError(
                    f"Inserted text exceeds {self.limits.max_single_write_chars:,} chars. "
                    "Split long additions into multiple insert_text calls."
                )
            self._check_staged_chars(len(text))
            if not doc.is_new and not ledger.has_read_document(doc.key):
                raise ValidationError(
                    f'Read "{doc.name}" with read_document(doc="{doc.key}") at least once before calling insert_text.'
                )

            current_md = doc.body_markdown
            next_md = self._apply_insert(current_md, text, position, doc.name)
            tree = self._parse_and_bind(next_md, doc.folder_parts)
            canonical_md, unresolved = self._commit_body(
                doc, (tree,), tool_name="insert_text", written_md=next_md, added_chars=len(text)
            )
            window = _changed_line_window(current_md, canonical_md)
            notices: list[str] = []
            if norm_notice := _normalization_notice(next_md, canonical_md):
                notices.append(norm_notice)
            for link in unresolved[:5]:
                notices.append(f"[links] [[{link}]] does not match any document and will stay unresolved.")
            header = (
                f'Staged insertion into "{clip(doc.name, 80)}" ({clip(doc.path, 120)}) '
                f"at {clip(position, 60)}. +{len(text)} chars."
            )
            echo, echoed = _format_edit_echo(header, canonical_md, window, notices, page_limit)
            ledger.shift_after_edit(doc.key, current_md, canonical_md, echoed_lines=echoed)
            self._record_success(doc.key)
            return echo
        except ValidationError as exc:
            raise self._record_failure(doc.key, exc) from exc

    def _insert_at_heading(self, body: str, text: str, prefix: str, heading: str, doc_name: str) -> str:
        if not heading:
            raise ValidationError(f"Specify a heading after {prefix!r}.")
        headings = _headings_with_lines(body)
        matches = [(idx, item) for idx, item in enumerate(headings) if item[2] == heading]
        if len(matches) != 1:
            listing = ", ".join(f"line {ln}: {h}" for ln, _, h in headings[:20]) or "(no headings)"
            reason = (
                f'Heading "{heading}" not found in "{doc_name}".'
                if not matches
                else f'Heading "{heading}" matches {len(matches)} places in "{doc_name}".'
            )
            raise ValidationError(f"{reason} Available headings: {listing}")
        match_idx, (line_no, level, _) = matches[0]
        lines = body.split("\n")
        if prefix == "before_heading:":
            return _join_blocks("\n".join(lines[: line_no - 1]), text, "\n".join(lines[line_no - 1 :]))
        if prefix == "after_heading:":
            return _join_blocks("\n".join(lines[:line_no]), text, "\n".join(lines[line_no:]))
        next_line = next((ln for ln, lvl, _ in headings[match_idx + 1 :] if lvl <= level), None)
        if next_line is None:
            return _join_blocks(body, text)
        return _join_blocks("\n".join(lines[: next_line - 1]), text, "\n".join(lines[next_line - 1 :]))

    def _apply_insert(self, body: str, text: str, position: str, doc_name: str) -> str:
        if position == "start":
            return _join_blocks(text, body)
        if position == "end":
            return _join_blocks(body, text)
        for prefix in ("after_heading:", "before_heading:", "end_of_section:"):
            if position.startswith(prefix):
                return self._insert_at_heading(body, text, prefix, position[len(prefix) :].strip(), doc_name)
        raise ValidationError(
            "Invalid position. Use 'start', 'end', 'after_heading:<heading>', "
            "'before_heading:<heading>', or 'end_of_section:<heading>'."
        )

    async def write_document(
        self,
        doc_ref: str,
        content: str,
        *,
        ledger: ReadLedger,
        page_limit: int,
    ) -> str:
        self._charge_write_call()
        doc = await self.load_document(doc_ref)
        self._begin_write(doc.key, adding_existing_doc=None if doc.is_new else EntityId(doc.key))

        try:
            if len(content) > self.limits.max_single_write_chars:
                raise ValidationError(
                    f"Content exceeds {self.limits.max_single_write_chars:,} chars. "
                    "Use edit_document or insert_text to write in segments."
                )
            self._check_staged_chars(len(content))
            if not doc.is_new:
                if len(doc.body_markdown) > self.limits.max_single_write_chars:
                    raise ValidationError(
                        f'"{doc.name}" has {len(doc.body_markdown):,} chars. '
                        "Use edit_document or insert_text for targeted changes."
                    )
                unread_line = ledger.first_unread_line(doc.key, doc.body_markdown)
                if unread_line is not None:
                    raise ValidationError(
                        f'Read all of "{doc.name}" before calling write_document '
                        f'(first unread line: {unread_line}). Call read_document(doc="{doc.key}", '
                        f"start_line={unread_line}) first, or use edit_document/insert_text."
                    )

            tree = self._parse_and_bind(content, doc.folder_parts)
            canonical_md, unresolved = self._commit_body(
                doc, (tree,), tool_name="write_document", written_md=content, added_chars=len(content)
            )
            window = _changed_line_window(doc.body_markdown, canonical_md)
            notices: list[str] = []
            if norm_notice := _normalization_notice(content, canonical_md):
                notices.append(norm_notice)
            for link in unresolved[:5]:
                notices.append(f"[links] [[{link}]] does not match any document and will stay unresolved.")
            header = (
                f'Staged full write to "{clip(doc.name, 80)}" ({clip(doc.path, 120)}). '
                f"{len(canonical_md)} chars ({canonical_md.count(chr(10)) + 1 if canonical_md else 0} lines)."
            )
            echo, _ = _format_edit_echo(header, canonical_md, window, notices, page_limit)
            ledger.mark_all_read(doc.key, canonical_md)
            self._record_success(doc.key)
            return echo
        except ValidationError as exc:
            raise self._record_failure(doc.key, exc) from exc

    def create_document(
        self,
        *,
        name: str,
        doc_type: str = "text",
        content: str = "",
        folder: str = "",
        summary: str = "",
        aliases: Sequence[str] = (),
        attributes: dict[str, JsonValue] | None = None,
        ledger: ReadLedger,
        page_limit: int,
    ) -> str:
        self._charge_write_call()
        self._begin_write(adding_creation=True)
        if len(content) > self.limits.max_single_write_chars:
            raise ValidationError(
                f"Initial content exceeds {self.limits.max_single_write_chars:,} chars. "
                "Create the document with the first section and append the rest with insert_text(position='end')."
            )
        clean_name, clean_aliases = _validate_doc_name_and_aliases(name, aliases)
        definition = self.schema.doc_type(doc_type)
        if definition is None:
            valid_types = ", ".join(spec.key for spec in self.schema.doc_types)
            raise ValidationError(f'Unknown document type "{doc_type}". Valid types: {valid_types}')
        attrs = dict(attributes or {})
        _validate_attributes_schema(definition, attrs)

        idx = self._tree_index()
        folder_id = self.resolve_folder(folder, allow_unfiled=False, index=idx) if folder else ""
        if folder_id and not ledger.has_seen(folder_id):
            raise ValidationError(f'Folder "{folder}" has not been inspected in this reply. Call list_folder first.')
        parent_id: str | None = folder_id or None
        self._check_unique_name_in_folder(clean_name, parent_id, index=idx)
        self._check_staged_chars(len(content) + len(summary) + len(clean_name))

        folder_parts = tuple(idx.folder_paths[folder_id].split("/")) if folder_id else ()
        temp_id = f"new:{self._new_doc_counter + 1}"

        # Build link catalog including the document being created so self-links resolve cleanly.
        existing_catalog = self.link_catalog()
        # Temporarily insert creation to resolve links against snapshot ∪ creations.
        fork = DocumentFork.empty()
        creation = StagedCreation(
            temp_id=temp_id,
            name=clean_name,
            doc_type=definition.key,
            summary=summary,
            aliases=clean_aliases,
            attributes=attrs,
            folder_id=parent_id,
            fork=fork,
            current_markdown="",
        )
        self.creations[temp_id] = creation
        self.tree_nodes.append(TreeNode(id=temp_id, kind="file", parent_id=parent_id))
        try:
            tree = self._parse_and_bind(content, folder_parts)
            if content:
                fork.commit_tree(tree, origin=self.reply_origin, message=f"create_document:{temp_id}")
            canonical_md = fork.project(self.link_catalog())
            linked_temps, unresolved = _extract_wiki_links(tree)
            linked_temps.discard(temp_id)
            creation.current_markdown = canonical_md
            creation.linked_temp_ids = linked_temps
            self._validate_current_staging()
        except BaseException:
            self.creations.pop(temp_id, None)
            self.tree_nodes.pop()
            _ = existing_catalog
            raise

        self._new_doc_counter += 1
        self.staged_chars += len(content) + len(summary) + len(clean_name)
        ledger.mark_all_read(temp_id, canonical_md)
        ledger.mark_seen(temp_id)

        path = self.doc_path(temp_id)
        notices: list[str] = []
        if content:
            if norm_notice := _normalization_notice(content, canonical_md):
                notices.append(norm_notice)
        for link in unresolved[:5]:
            notices.append(f"[links] [[{link}]] does not match any document and will stay unresolved.")
        line_count = canonical_md.count("\n") + 1 if canonical_md else 0
        header = (
            f'Staged new document "{clip(clean_name, 80)}" (id={temp_id}, type={definition.key}, '
            f"path={clip(path, 120)}). {len(canonical_md)} chars, {line_count} lines."
        )
        window = (1, min(line_count, 12)) if line_count else (1, 0)
        echo, _ = _format_edit_echo(header, canonical_md, window, notices, page_limit)
        return echo

    def _resolve_doc_type_schema(self, doc: StagedDocument, next_type: str) -> DocumentTypeSchema:
        definition = self.schema.doc_type(next_type)
        if definition is not None:
            return definition
        if doc.base_entity and doc.base_entity.source and next_type == doc.base_entity.doc_type:
            return DocumentTypeSchema(key=next_type, label=next_type)
        valid_types = ", ".join(spec.key for spec in self.schema.doc_types)
        raise ValidationError(f'Unknown document type "{next_type}". Valid types: {valid_types}')

    def _apply_staged_fields(
        self,
        doc: StagedDocument,
        *,
        clean_name: str,
        doc_type_key: str,
        next_summary: str,
        clean_aliases: tuple[str, ...],
        next_attrs: dict[str, JsonValue],
        supplied: tuple[bool, bool, bool, bool, bool],
    ) -> None:
        if doc.is_new:
            created = self.creations[doc.key]
            created.name, created.doc_type = clean_name, doc_type_key
            created.summary, created.aliases, created.attributes = next_summary, clean_aliases, next_attrs
            return
        entity = self.view.entities[doc.key]
        staged = self.fields.setdefault(entity.id, StagedFields())
        has_name, has_type, has_summary, has_aliases, has_attrs = supplied
        if has_name:
            staged.name = None if clean_name == entity.name else clean_name
        if has_type:
            staged.doc_type = None if doc_type_key == entity.doc_type else doc_type_key
        if has_summary:
            staged.summary = None if next_summary == entity.summary else next_summary
        if has_aliases:
            staged.aliases = None if clean_aliases == entity.aliases else clean_aliases
        if has_attrs:
            staged.attributes = None if next_attrs == entity.attributes else next_attrs
        if staged.is_empty():
            self.fields.pop(entity.id, None)

    def set_document_fields(
        self,
        doc_ref: str,
        *,
        name: str | None = None,
        doc_type: str | None = None,
        summary: str | None = None,
        aliases: Sequence[str] | None = None,
        attributes: dict[str, JsonValue] | None = None,
        ledger: ReadLedger,
        page_limit: int,
    ) -> str:
        self._charge_write_call()
        if all(value is None for value in (name, doc_type, summary, aliases, attributes)):
            raise ValidationError("Supply at least one field to update (name, doc_type, summary, aliases, attributes).")
        doc_key = self.resolve_document_key(doc_ref)
        doc = self._build_document(doc_key)
        self._begin_write(doc.key, adding_existing_doc=None if doc.is_new else EntityId(doc.key))

        try:
            if not doc.is_new and not ledger.has_read_header(doc.key):
                raise ValidationError(
                    f'Read the header of "{doc.name}" with read_document(doc="{doc.key}", start_line=1) '
                    "before calling set_document_fields."
                )
            clean_name, clean_aliases = _validate_doc_name_and_aliases(
                doc.name if name is None else name, doc.aliases if aliases is None else aliases
            )
            definition = self._resolve_doc_type_schema(doc, doc.doc_type if doc_type is None else doc_type)
            next_attrs = _merge_patch(doc.attributes, attributes) if attributes is not None else dict(doc.attributes)
            _validate_attributes_schema(definition, next_attrs)
            next_summary = doc.summary if summary is None else summary
            added = (
                (len(clean_name) if name is not None else 0)
                + (len(next_summary) if summary is not None else 0)
                + (len(compact(attributes)) if attributes is not None else 0)
            )
            self._check_staged_chars(added)
            idx = self._tree_index()
            current_parent = idx.parents.get(doc.key, "")
            parent_id = None if (not current_parent or current_parent == idx.unfiled) else current_parent
            if name is not None:
                self._check_unique_name_in_folder(clean_name, parent_id, exclude_doc_key=doc.key, index=idx)
            prev_created = (
                (
                    self.creations[doc.key].name,
                    self.creations[doc.key].doc_type,
                    self.creations[doc.key].summary,
                    self.creations[doc.key].aliases,
                    dict(self.creations[doc.key].attributes),
                )
                if doc.is_new
                else None
            )
            prev_existing = (
                replace(self.fields[EntityId(doc.key)])
                if (not doc.is_new and EntityId(doc.key) in self.fields)
                else None
            )
            self._apply_staged_fields(
                doc,
                clean_name=clean_name,
                doc_type_key=definition.key,
                next_summary=next_summary,
                clean_aliases=clean_aliases,
                next_attrs=next_attrs,
                supplied=(
                    name is not None,
                    doc_type is not None,
                    summary is not None,
                    aliases is not None,
                    attributes is not None,
                ),
            )
            try:
                self._validate_current_staging()
            except BaseException:
                if prev_created is not None:
                    created = self.creations[doc.key]
                    (
                        created.name,
                        created.doc_type,
                        created.summary,
                        created.aliases,
                        created.attributes,
                    ) = prev_created
                elif prev_existing is None:
                    self.fields.pop(EntityId(doc.key), None)
                else:
                    self.fields[EntityId(doc.key)] = prev_existing
                raise
            self.staged_chars += added
            self._record_success(doc.key)
            updated = self._build_document(doc.key)
            card: dict[str, object] = {
                **self.document_card(updated),
                "summary": clip(updated.summary, 300),
                "aliases": [clip(a, 80) for a in updated.aliases[:20]],
                "attributes": updated.attributes,
            }
            header = f'Staged field update to "{clip(updated.name, 80)}" ({clip(updated.path, 120)}).\n'
            result = header + compact(fit_metadata(card, max(64, page_limit - len(header))))
            return result[:page_limit]
        except ValidationError as exc:
            raise self._record_failure(doc.key, exc) from exc

    def _tree_create_folder(
        self, state: _TreeBatchState, item: TreeOperationInput, idx: _TreeIndex, prefix: str
    ) -> None:
        if not item.name:
            raise ValidationError(f"{prefix}create_folder requires name.")
        folder_name = _validate_folder_name(item.name)
        parent_ref = item.parent or ""
        parent_id = self.resolve_folder(parent_ref, allow_unfiled=False, index=idx) if parent_ref else ""
        if parent_id:
            state.require_seen(
                parent_id, f'{prefix}Parent folder "{parent_ref}" has not been inspected. Call list_folder first.'
            )
        for sibling_id in idx.children.get(parent_id, ()):
            if sibling_id in idx.folders and idx.folders[sibling_id].name.casefold() == folder_name.casefold():
                raise ValidationError(f'{prefix}A folder named "{folder_name}" already exists in that parent folder.')
        state.folder_counter += 1
        temp_folder_id = f"new_folder:{state.folder_counter}"
        real_folder_id = f"fld_{uuid.uuid4().hex[:12]}"
        state.new_folders[temp_folder_id] = real_folder_id
        state.nodes.append(TreeNode(id=temp_folder_id, kind="folder", name=folder_name, parent_id=parent_id or None))
        state.created_folders.append((temp_folder_id, folder_name))
        state.ops.append(
            {
                "op": "create_folder",
                "temp_id": temp_folder_id,
                "folder_id": real_folder_id,
                "name": folder_name,
                "parent": state.new_folders.get(parent_id, parent_id) if parent_id else "",
            }
        )
        state.mark_affected(parent_id)
        state.mark_affected(temp_folder_id)

    def _check_move_targets(
        self,
        resolved_items: list[tuple[str, Literal["folder", "file"]]],
        seen_in_move: set[str],
        dest_id: str,
        idx: _TreeIndex,
        prefix: str,
    ) -> None:
        for node_id, kind in resolved_items:
            if kind == "folder":
                cursor = dest_id
                while cursor:
                    if cursor == node_id:
                        raise ValidationError(f'{prefix}Cannot move folder "{node_id}" into itself or a child.')
                    cursor = idx.parents.get(cursor, "")
        dest_folders = {
            idx.folders[c].name.casefold()
            for c in idx.children.get(dest_id, ())
            if c not in seen_in_move and c in idx.folders
        }
        dest_files = {
            normalize_name(self._effective_name(c))
            for c in idx.children.get(dest_id, ())
            if c not in seen_in_move and c not in idx.folders
        }
        for node_id, kind in resolved_items:
            if kind == "folder":
                fname = idx.folders[node_id].name.casefold()
                if fname in dest_folders:
                    raise ValidationError(
                        f'{prefix}Destination already contains a folder named "{idx.folders[node_id].name}".'
                    )
                dest_folders.add(fname)
            else:
                dname = self._effective_name(node_id)
                dnorm = normalize_name(dname)
                if dnorm in dest_files:
                    raise ValidationError(f'{prefix}Destination already contains a document named "{dname}".')
                dest_files.add(dnorm)

    def _resolve_move_items(
        self, state: _TreeBatchState, items: Sequence[str], idx: _TreeIndex, prefix: str
    ) -> tuple[list[tuple[str, Literal["folder", "file"]]], set[str]]:
        resolved_items: list[tuple[str, Literal["folder", "file"]]] = []
        seen_in_move: set[str] = set()
        for raw_item in items:
            node_id, kind = self._resolve_tree_item(raw_item, idx)
            if node_id in seen_in_move:
                raise ValidationError(f'{prefix}Duplicate item "{raw_item}" in move.')
            seen_in_move.add(node_id)
            state.require_seen(
                node_id,
                f'{prefix}Item "{raw_item}" has not been inspected in this reply. '
                "Call list_folder, find_documents, or search_text first.",
            )
            if node_id.startswith("new:"):
                state.depends_on.add(node_id)
            resolved_items.append((node_id, kind))
        return resolved_items, seen_in_move

    def _resolve_before_anchor(
        self,
        before_ref: str | None,
        dest_id: str,
        seen_in_move: set[str],
        idx: _TreeIndex,
        node_by_id: dict[str, TreeNode],
        prefix: str,
    ) -> str | None:
        if not before_ref:
            return None
        b_id, _ = self._resolve_tree_item(before_ref, idx)
        if b_id in seen_in_move:
            raise ValidationError(f"{prefix}Cannot place an item before itself.")
        if idx.parents.get(b_id, "") != dest_id:
            raise ValidationError(f'{prefix}before target "{before_ref}" is not in the destination folder.')
        if b_id not in node_by_id:
            raise ValidationError(
                f'{prefix}before target "{before_ref}" is not filed in the destination folder. '
                "Move it into the folder first or omit before."
            )
        return b_id

    def _tree_move(self, state: _TreeBatchState, item: TreeOperationInput, idx: _TreeIndex, prefix: str) -> None:
        if not item.items:
            raise ValidationError(f"{prefix}move requires a non-empty items list.")
        dest_ref = item.to or ""
        dest_id = self.resolve_folder(dest_ref, allow_unfiled=False, index=idx) if dest_ref else ""
        if dest_id:
            state.require_seen(
                dest_id, f'{prefix}Destination folder "{dest_ref}" has not been inspected. Call list_folder first.'
            )
        resolved_items, seen_in_move = self._resolve_move_items(state, item.items, idx, prefix)
        self._check_move_targets(resolved_items, seen_in_move, dest_id, idx, prefix)

        node_by_id = {n.id: n for n in state.nodes}
        before_id = self._resolve_before_anchor(item.before, dest_id, seen_in_move, idx, node_by_id, prefix)
        moved_nodes: list[TreeNode] = []
        for node_id, kind in resolved_items:
            old_parent = idx.parents.get(node_id, "")
            if old_parent != idx.unfiled:
                state.mark_affected(old_parent)
            existing_node = node_by_id.get(node_id)
            moved_nodes.append(
                replace(existing_node, parent_id=dest_id or None)
                if existing_node is not None
                else TreeNode(id=node_id, kind=kind, parent_id=dest_id or None)
            )
        state.nodes = [n for n in state.nodes if n.id not in seen_in_move]
        if before_id is not None:
            insert_at = next((i for i, n in enumerate(state.nodes) if n.id == before_id), None)
            if insert_at is None:
                raise ValidationError(
                    f'{prefix}before target "{item.before}" is not filed in the destination folder. '
                    "Move it into the folder first or omit before."
                )
            state.nodes[insert_at:insert_at] = moved_nodes
        else:
            state.nodes.extend(moved_nodes)
        state.ops.append(
            {
                "op": "move",
                "items": [state.new_folders.get(nid, nid) for nid, _ in resolved_items],
                "to": state.new_folders.get(dest_id, dest_id) if dest_id else "",
                "before": state.new_folders.get(before_id, before_id) if before_id else "",
            }
        )
        state.mark_affected(dest_id)

    def _tree_rename_folder(
        self, state: _TreeBatchState, item: TreeOperationInput, idx: _TreeIndex, prefix: str
    ) -> None:
        if not item.folder or not item.name:
            raise ValidationError(f"{prefix}rename_folder requires folder and name.")
        folder_id = self.resolve_folder(item.folder, allow_unfiled=False, index=idx)
        if not folder_id:
            raise ValidationError(f"{prefix}Cannot rename the root folder.")
        state.require_seen(folder_id, f'{prefix}Folder "{item.folder}" has not been inspected. Call list_folder first.')
        new_name = _validate_folder_name(item.name)
        parent_id = idx.parents.get(folder_id, "")
        for sibling_id in idx.children.get(parent_id, ()):
            if (
                sibling_id != folder_id
                and sibling_id in idx.folders
                and idx.folders[sibling_id].name.casefold() == new_name.casefold()
            ):
                raise ValidationError(f'{prefix}A folder named "{new_name}" already exists in that parent folder.')
        state.nodes = [replace(n, name=new_name) if n.id == folder_id else n for n in state.nodes]
        state.ops.append(
            {"op": "rename_folder", "folder": state.new_folders.get(folder_id, folder_id), "name": new_name}
        )
        state.mark_affected(parent_id)

    def _tree_delete_folder(
        self, state: _TreeBatchState, item: TreeOperationInput, idx: _TreeIndex, prefix: str
    ) -> None:
        if not item.folder:
            raise ValidationError(f"{prefix}delete_folder requires folder.")
        folder_id = self.resolve_folder(item.folder, allow_unfiled=False, index=idx)
        if not folder_id:
            raise ValidationError(f"{prefix}Cannot delete the root folder.")
        state.require_seen(folder_id, f'{prefix}Folder "{item.folder}" has not been inspected. Call list_folder first.')
        remaining = idx.children.get(folder_id, ())
        if remaining:
            raise ValidationError(
                f'{prefix}Folder "{idx.folders[folder_id].name}" is not empty '
                f"({len(remaining)} item(s) inside). Move items out before deleting."
            )
        parent_id = idx.parents.get(folder_id, "")
        state.nodes = [n for n in state.nodes if n.id != folder_id]
        state.ops.append({"op": "delete_folder", "folder": state.new_folders.get(folder_id, folder_id)})
        state.mark_affected(parent_id)

    def _format_tree_echo(self, state: _TreeBatchState, final_idx: _TreeIndex, page_limit: int) -> str:
        summary: dict[str, object] = {
            "staged_tree_ops": len(state.ops),
            **(
                {"created_folders": [{"id": fid, "name": fname} for fid, fname in state.created_folders]}
                if state.created_folders
                else {}
            ),
        }
        folders_out: list[dict[str, object]] = []
        room = max(120, page_limit - len(compact(summary)) - 48)
        for fid in state.affected_folders:
            if fid and fid not in final_idx.folders:
                continue
            children_cards = [
                self.folder_card(c, final_idx)
                if c in final_idx.folders
                else {"kind": "file", **self.document_card(self._build_document(c, index=final_idx))}
                for c in final_idx.children.get(fid, ())[:20]
            ]
            entry: dict[str, object] = {
                "folder": final_idx.folder_paths.get(fid, "/") if fid else "/",
                "id": fid,
                "items": limited_items(children_cards, max(60, room // max(1, len(state.affected_folders)))),
            }
            if len(compact([*folders_out, entry])) <= room:
                folders_out.append(entry)
        summary["affected"] = folders_out
        text = compact(summary)
        return text if len(text) <= page_limit else compact(fit_metadata(summary, page_limit))

    def edit_tree(
        self,
        operations: Sequence[TreeOperationInput],
        *,
        ledger: ReadLedger,
        page_limit: int,
    ) -> str:
        self._charge_write_call()
        if not operations:
            raise ValidationError("Supply at least one tree operation.")
        if len(self.tree_ops) + len(operations) > self.limits.max_tree_ops:
            raise ValidationError(f"Tree operation limit ({self.limits.max_tree_ops} per reply) exceeded.")
        self._begin_write(adding_tree=True)

        state = _TreeBatchState(
            nodes=list(self.tree_nodes),
            folder_counter=self._new_folder_counter,
            new_folders=dict(self.new_folder_real_ids),
            ledger=ledger,
        )
        handlers = {
            "create_folder": self._tree_create_folder,
            "move": self._tree_move,
            "rename_folder": self._tree_rename_folder,
            "delete_folder": self._tree_delete_folder,
        }
        for step, item in enumerate(operations, start=1):
            prefix = f"Tree op #{step}: " if len(operations) > 1 else ""
            handlers[item.op](state, item, self._tree_index(state.nodes), prefix)

        prev_nodes = list(self.tree_nodes)
        prev_counter = self._new_folder_counter
        prev_new_folders = dict(self.new_folder_real_ids)
        prev_ops_len = len(self.tree_ops)
        prev_depends = set(self.tree_depends_on)
        prev_referenced = set(self.tree_referenced_existing)
        self.tree_nodes = state.nodes
        self._new_folder_counter = state.folder_counter
        self.new_folder_real_ids = state.new_folders
        self.tree_ops.extend(state.ops)
        self.tree_depends_on.update(state.depends_on)
        self.tree_referenced_existing.update(state.referenced_existing)
        try:
            self._validate_current_staging()
        except BaseException:
            self.tree_nodes = prev_nodes
            self._new_folder_counter = prev_counter
            self.new_folder_real_ids = prev_new_folders
            del self.tree_ops[prev_ops_len:]
            self.tree_depends_on = prev_depends
            self.tree_referenced_existing = prev_referenced
            raise
        final_idx = self._tree_index()
        for temp_id, created in self.creations.items():
            parent = final_idx.parents.get(temp_id, "")
            created.folder_id = None if (not parent or parent == final_idx.unfiled) else parent
        for temp_folder_id, _ in state.created_folders:
            ledger.mark_seen(temp_folder_id)
        return self._format_tree_echo(state, final_idx, page_limit)

    def _resolve_tree_item(self, ref: str, idx: _TreeIndex) -> tuple[str, Literal["folder", "file"]]:
        if ref.startswith("doc:"):
            return self.resolve_document_key(ref, index=idx), "file"
        if ref in idx.folders:
            if ref == idx.unfiled:
                raise ValidationError("Cannot move the virtual __unfiled__ folder.")
            return ref, "folder"
        if ref in self.creations or ref in self.view.entities:
            return ref, "file"
        # Try folder path match first if exact folder path exists, else document resolution.
        folder_matches = [
            key
            for key, path in idx.folder_paths.items()
            if key != idx.unfiled and path.casefold() == ref.strip("/").casefold()
        ]
        if len(folder_matches) == 1:
            # Check if a document also has the exact same path/name.
            try:
                doc_match = self.resolve_document_key(ref, index=idx)
            except ValidationError:
                return folder_matches[0], "folder"
            raise ValidationError(
                f'Ambiguous reference "{ref}" matches both folder {folder_matches[0]} and document {doc_match}. '
                "Use an explicit ID."
            )
        return self.resolve_document_key(ref, index=idx), "file"

    def set_workspace_fields(
        self,
        *,
        name: str | None = None,
        description: str | None = None,
        page_limit: int,
    ) -> str:
        self._charge_write_call()
        if name is None and description is None:
            raise ValidationError("Supply name and/or description to update workspace fields.")
        self._begin_write(adding_workspace=True)
        if name is not None:
            clean_name = name.strip()
            if not clean_name:
                raise ValidationError("Workspace name cannot be blank.")
            name = clean_name
        if description is not None and len(description) > self.limits.max_single_write_chars:
            raise ValidationError(f"Workspace description exceeds {self.limits.max_single_write_chars:,} chars.")
        added = (len(name) if name is not None else 0) + (len(description) if description is not None else 0)
        self._check_staged_chars(added)

        prev_workspace_fields = dict(self.workspace_fields)
        snapshot = self.view.snapshot
        if name is not None:
            if name == snapshot.name:
                self.workspace_fields.pop("name", None)
            else:
                self.workspace_fields["name"] = name
        if description is not None:
            if description == snapshot.description:
                self.workspace_fields.pop("description", None)
            else:
                self.workspace_fields["description"] = description
        try:
            self._validate_current_staging()
        except BaseException:
            self.workspace_fields = prev_workspace_fields
            raise
        self.staged_chars += added
        kind = "module" if snapshot.module else "world"
        card: dict[str, object] = {
            "kind": kind,
            "name": self.workspace_fields.get("name", snapshot.name),
            "description": clip(self.workspace_fields.get("description", snapshot.description), 400),
            "staged": bool(self.workspace_fields),
        }
        header = f"Staged {kind} metadata update.\n"
        result = header + compact(fit_metadata(card, max(64, page_limit - len(header))))
        return result[:page_limit]

    # ------------------------------------------------------------------
    # Inspection and rollback
    # ------------------------------------------------------------------

    def _summarize_changes(self, offset: int, page_limit: int) -> str:
        if not self.has_changes():
            return "No staged changes."
        idx = self._tree_index()
        items: list[dict[str, object]] = [
            {
                "action": "create",
                "id": created.temp_id,
                "name": clip(created.name, 100),
                "type": created.doc_type,
                "path": clip(self.doc_path(created.temp_id, idx), 180),
                "body_chars": len(created.current_markdown),
            }
            for created in self.creations.values()
        ]
        modified_ids = sorted(
            {eid for eid, b in self.bodies.items() if b.dirty}
            | {eid for eid, f in self.fields.items() if not f.is_empty()}
        )
        for eid in modified_ids:
            doc = self._build_document(eid, index=idx)
            body, fld = self.bodies.get(eid), self.fields.get(eid)
            changed_fields = [
                k
                for k in ("name", "doc_type", "summary", "aliases", "attributes")
                if fld and getattr(fld, k) is not None
            ]
            entry: dict[str, object] = {
                "action": "edit",
                "id": eid,
                "name": clip(doc.name, 100),
                "path": clip(doc.path, 180),
            }
            if body is not None and body.dirty:
                entry["body_delta_chars"] = len(body.current_markdown) - len(body.base_markdown)
                entry["commits"] = body.fork.commit_count if body.fork else 0
            if changed_fields:
                entry["fields"] = changed_fields
            items.append(entry)
        if self.workspace_fields:
            items.append({"action": "workspace_fields", "fields": sorted(self.workspace_fields)})
        if self.tree_ops:
            items.append({"action": "edit_tree", "tree_ops": len(self.tree_ops)})
        kept = limited_items(items[offset:], max(120, page_limit - 80))
        next_offset = offset + len(kept) if offset + len(kept) < len(items) else None
        return compact({"total": len(items), "next_offset": next_offset, "changes": kept})

    def view_changes(self, doc_ref: str = "", *, offset: int = 0, page_limit: int) -> str:
        if offset < 0:
            raise ValidationError("Offset must be nonnegative.")
        if not doc_ref:
            return self._summarize_changes(offset, page_limit)
        doc = self._build_document(self.resolve_document_key(doc_ref))
        diff_lines: list[str] = self._document_diff_lines(doc) if doc.staged else []
        if not diff_lines:
            return f'No staged changes for "{doc.name}".'
        full_diff = "\n".join(diff_lines)
        if offset > len(full_diff):
            raise ValidationError("Offset is beyond the end of the diff.")
        chunk = full_diff[offset : offset + max(120, page_limit - 48)]
        end = offset + len(chunk)
        footer = f"\nContinue at offset={end}" if end < len(full_diff) else "\nEnd of diff"
        return chunk + footer

    def _document_diff_lines(self, doc: StagedDocument) -> list[str]:
        before_lines: list[str] = []
        after_lines: list[str] = []
        base = doc.base_entity
        for label, before_val, after_val in (
            ("name", base.name if base else None, doc.name),
            ("doc_type", base.doc_type if base else None, doc.doc_type),
            ("summary", base.summary if base else None, doc.summary),
            ("aliases", list(base.aliases) if base else None, list(doc.aliases)),
            ("attributes", base.attributes if base else None, doc.attributes),
        ):
            if before_val != after_val:
                if before_val is not None:
                    before_lines.append(f"{label}: {compact(before_val)}")
                after_lines.append(f"{label}: {compact(after_val)}")
        if doc.base_markdown != doc.body_markdown:
            before_lines.extend(doc.base_markdown.splitlines())
            after_lines.extend(doc.body_markdown.splitlines())
        return list(
            difflib.unified_diff(
                before_lines,
                after_lines,
                fromfile=f"a/{doc.path}",
                tofile=f"b/{doc.path}",
                lineterm="",
            )
        )

    def _discard_new_creation(self, doc_key: str, doc_name: str, ledger: ReadLedger) -> str:
        self.creations.pop(doc_key, None)
        self.tree_nodes = [n for n in self.tree_nodes if n.id != doc_key]
        self.tree_depends_on.discard(doc_key)
        cleaned_ops: list[dict[str, JsonValue]] = []
        for op in self.tree_ops:
            if op.get("op") == "move" and isinstance(op.get("items"), list):
                remaining = [x for x in op["items"] if x != doc_key]
                if remaining:
                    cleaned_ops.append({**op, "items": remaining})
            else:
                cleaned_ops.append(op)
        self.tree_ops = cleaned_ops
        for body in self.bodies.values():
            body.linked_temp_ids.discard(doc_key)
        for other in self.creations.values():
            other.linked_temp_ids.discard(doc_key)
        ledger.discard_new_doc(doc_key)
        self._failures.pop(doc_key, None)
        self._locked_docs.discard(doc_key)
        return f'Discarded staged new document "{doc_name}" ({doc_key}).'

    def discard_changes(self, doc_ref: str, *, ledger: ReadLedger) -> str:
        doc_key = self.resolve_document_key(doc_ref)
        doc = self._build_document(doc_key)
        if doc.is_new:
            return self._discard_new_creation(doc_key, doc.name, ledger)
        entity_id = EntityId(doc_key)
        had_changes = False
        body = self.bodies.get(entity_id)
        if body is not None and body.dirty:
            if body.fork is not None:
                body.fork.reset()
            body.current_markdown = body.base_markdown
            body.dirty = False
            body.version += 1
            body.linked_temp_ids.clear()
            self._touch_clean_fork(entity_id)
            had_changes = True
        if self.fields.pop(entity_id, None) is not None:
            had_changes = True
        ledger.restore_base_coverage(doc_key)
        self._failures.pop(doc_key, None)
        if not had_changes:
            return f'No staged changes to discard for "{doc.name}".'
        return f'Discarded staged changes for "{doc.name}".'

    # ------------------------------------------------------------------
    # Completion check & proposal compilation
    # ------------------------------------------------------------------

    def has_changes(self) -> bool:
        return bool(
            self.creations
            or any(b.dirty for b in self.bodies.values())
            or any(not f.is_empty() for f in self.fields.values())
            or self.tree_ops
            or self.workspace_fields
        )

    def completion_check(self, ledger: ReadLedger) -> Callable[[], Awaitable[str | None]]:
        """Belt-and-suspenders check verifying read-before-write, seen-node and proposal compilation invariants."""

        async def verify() -> str | None:
            for eid, body in self.bodies.items():
                if body.dirty and not ledger.has_read_document(eid):
                    return (
                        f'Document "{self._effective_name(eid)}" ({eid}) was modified without reading it first. '
                        f'Call read_document(doc="{eid}") or discard_changes(doc="{eid}").'
                    )
            for eid, fld in self.fields.items():
                if not fld.is_empty() and not ledger.has_read_header(eid):
                    return (
                        f'Fields of "{self._effective_name(eid)}" ({eid}) were modified without reading its header. '
                        f'Call read_document(doc="{eid}", start_line=1) or discard_changes(doc="{eid}").'
                    )
            for node_id in sorted(self.tree_referenced_existing):
                if not ledger.has_seen(node_id):
                    return (
                        f'Tree operation referenced unseen node "{node_id}". '
                        "Inspect folders with list_folder or find_documents first."
                    )
            if self.has_changes():
                try:
                    ops = self.compile_operations(self.view.snapshot)
                    _validate_compiled_operations(self.view.snapshot, ops)
                except ValidationError as exc:
                    return (
                        f"Staged proposal validation failed: {exc.message} "
                        "Inspect staged edits with view_changes and fix or discard_changes on the affected document."
                    )
            return None

        return verify

    def _compile_file_tree(self) -> tuple[TreeNode, ...]:
        """Compile the virtual tree into permanent folder IDs + existing IDs + new:N placeholders."""
        compiled: list[TreeNode] = []
        seen_files: set[str] = set()
        for node in self.tree_nodes:
            node_id = self.new_folder_real_ids.get(node.id, node.id)
            parent_id = self.new_folder_real_ids.get(node.parent_id, node.parent_id) if node.parent_id else None
            compiled.append(TreeNode(id=node_id, kind=node.kind, name=node.name, parent_id=parent_id))
            if node.kind == "file":
                seen_files.add(node_id)
        # Ensure every unfiled existing entity is present so validate_tree passes on replace_tree.
        for eid in self.view.entities:
            if eid not in seen_files:
                compiled.append(TreeNode(id=eid, kind="file", parent_id=None))
        return tuple(compiled)

    def _compile_creation_ops(self) -> list[Operation]:
        ops: list[Operation] = []
        for temp_id, created in self.creations.items():
            deps = set(created.linked_temp_ids)
            real_parent_id: str | None = None
            if created.folder_id:
                if created.folder_id in self.new_folder_real_ids:
                    deps.add(created.folder_id)
                    real_parent_id = self.new_folder_real_ids[created.folder_id]
                else:
                    real_parent_id = created.folder_id
            ops.append(
                Operation(
                    action="create_entity",
                    name=created.name,
                    doc_type=created.doc_type,
                    summary=created.summary or None,
                    aliases=created.aliases or None,
                    attributes=created.attributes or None,
                    body_markdown=created.current_markdown,
                    temp_id=temp_id,
                    parent_id=real_parent_id,
                    depends_on=tuple(sorted(deps)) or None,
                )
            )
        return ops

    def _compile_update_ops(self) -> list[Operation]:
        ops: list[Operation] = []
        modified_ids = sorted(
            {eid for eid, b in self.bodies.items() if b.dirty}
            | {eid for eid, f in self.fields.items() if not f.is_empty()}
        )
        for eid in modified_ids:
            entity = self.view.entities[eid]
            body, fld = self.bodies.get(eid), self.fields.get(eid)
            body_dirty = body is not None and body.dirty
            body_base = body_update = body_markdown = None
            deps: set[str] = set()
            if body_dirty:
                if body is None or body.fork is None:
                    raise RuntimeError(f"Staged fork missing for modified document {eid}")
                delta = body.fork.export_delta()
                if len(delta) > self.limits.max_body_update_bytes:
                    raise ValidationError(
                        f'Staged delta for "{entity.name}" exceeded {self.limits.max_body_update_bytes:,} bytes.'
                    )
                body_markdown = body.current_markdown
                body_base = _encode_bytes(body.base_frontiers)
                body_update = _encode_bytes(delta)
                deps.update(body.linked_temp_ids)
            before = BeforeState(
                name=entity.name,
                doc_type=entity.doc_type,
                summary=entity.summary,
                attributes=entity.attributes,
                aliases=entity.aliases,
                body_markdown=body.base_markdown if body is not None else entity.body_markdown,
            )
            ops.append(
                Operation(
                    action="update_entity",
                    entity_id=eid,
                    name=fld.name if fld else None,
                    doc_type=fld.doc_type if fld else None,
                    summary=fld.summary if fld else None,
                    aliases=fld.aliases if fld else None,
                    attributes=fld.attributes if fld else None,
                    body_markdown=body_markdown,
                    before=before,
                    body_base=body_base,
                    body_update=body_update,
                    depends_on=tuple(sorted(deps)) or None,
                )
            )
        return ops

    def compile_operations(self, snapshot: Snapshot) -> tuple[Operation, ...]:
        """Compile all staged changes into reviewable Operation objects with server-only CRDT/tree metadata."""
        operations: list[Operation] = [*self._compile_creation_ops(), *self._compile_update_ops()]
        if self.workspace_fields:
            if snapshot.module is not None:
                operations.append(
                    Operation(
                        action="update_module",
                        name=self.workspace_fields.get("name"),
                        description=self.workspace_fields.get("description"),
                        before=BeforeState(name=snapshot.module.title, description=snapshot.module.seed),
                    )
                )
            else:
                operations.append(
                    Operation(
                        action="update_world",
                        name=self.workspace_fields.get("name"),
                        description=self.workspace_fields.get("description"),
                        before=BeforeState(name=snapshot.world.name, description=snapshot.world.description),
                    )
                )
        if self.tree_ops:
            operations.append(
                Operation(
                    action="replace_tree",
                    file_tree=self._compile_file_tree(),
                    before=BeforeState(file_tree=snapshot.world.file_tree),
                    tree_ops=tuple(self.tree_ops),
                    depends_on=tuple(sorted(self.tree_depends_on)) or None,
                    provides=tuple(sorted(self.new_folder_real_ids)) or None,
                )
            )
        return tuple(operations)

    def _validate_current_staging(self) -> None:
        """Immediately compile and validate current staged changes so invalid edits fail inside the tool call."""
        ops = self.compile_operations(self.view.snapshot)
        _validate_compiled_operations(self.view.snapshot, ops)

    def to_proposal(
        self,
        snapshot: Snapshot,
        *,
        answer: str,
        target: AuthoringTarget,
        citations: tuple[Citation, ...],
        session_id: AuthoringSessionId | None,
        created_at: datetime,
    ) -> Proposal:
        """Compile all staged changes into a standard Proposal with server-only CRDT/tree metadata."""
        ops_tuple = self.compile_operations(snapshot)
        _validate_compiled_operations(snapshot, ops_tuple)
        return Proposal(
            id=new_authoring_proposal_id(),
            world_id=snapshot.world.id,
            module_id=snapshot.module.id if snapshot.module else None,
            target=target,
            session_id=session_id,
            status="pending",
            summary=answer,
            operations=ops_tuple,
            citations=citations,
            base_revision=snapshot.revision,
            created_at=created_at,
        )


__all__ = [
    "BodyLoader",
    "StagedBody",
    "StagedCreation",
    "StagedDocument",
    "StagedFields",
    "StagingArea",
    "StagingLimits",
    "TextEdit",
    "TreeOperationInput",
    "outline_from_markdown",
]
