"""Paged reads and staged interactive edits for one authoring request."""

from __future__ import annotations

import difflib
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from fireside_kernel.errors import ValidationError
from pydantic import JsonValue

from fireside.agents.loop import LoopTool
from fireside.agents.tools import ToolOutputBudget, TurnDeps, check_tool_names, define_tool
from fireside.authoring.staging.area import StagedDocument, StagingArea
from fireside.authoring.staging.edit import TextEdit, outline_from_markdown
from fireside.authoring.staging.tree import TreeOperationInput
from fireside.authoring.status import StatusCallback, emit_status, status_message
from fireside.authoring.workspace import (
    ReadLedger,
    ReadRange,
    WorkspaceView,
    clip,
    compact,
    fit_metadata,
    legacy_excerpt,
    limited_items,
    outline,
)
from fireside.models.authoring import Citation, Operation
from fireside.models.world import Entity

Row = dict[str, Any]
CONTINUED = " ↩ continues"


def _prefix(text: str, budget: int) -> str:
    """Longest prefix whose JSON string fits, including escapes and the enclosing quotes."""
    low, high = 0, min(len(text), budget)
    while low < high:
        mid = (low + high + 1) // 2
        if len(compact(text[:mid])) <= budget:
            low = mid
        else:
            high = mid - 1
    return text[:low]


def _page[T](
    items: Sequence[T],
    offset: int,
    count: int,
    chars: int,
    row: Callable[[T, int], Row],
    *,
    header: Row | None = None,
    last_offset: int | None = None,
) -> Row:
    if offset < 0 or (last_offset is not None and offset > last_offset):
        raise ValidationError("Offset is outside the available search range")
    result: Row = {**(header or {}), "total": len(items), "next_offset": None, "items": []}
    # Reserve space for the longest possible navigation footer before admitting any row.
    room = chars - len(compact(result)) - len(str(len(items))) - 1
    remaining = room
    for item in items[offset : offset + count]:
        record = row(item, room - 1)
        size = len(compact(record)) + 1
        if size > remaining:
            break
        result["items"].append(record)
        remaining -= size
    end = offset + len(result["items"])
    if end < len(items) and (last_offset is None or end <= last_offset):
        result["next_offset"] = end
    return result


def change_card(op: Operation) -> Row:
    name = op.name or (op.before.name if op.before else None) or op.entity_id
    return {"kind": op.action, "document": clip(name, 120) if name else None}


def _diff(op: Operation) -> str:
    def lines(before: bool) -> list[str]:
        state = op.before if before else op
        if state is None:
            return []
        result: list[str] = []
        for key in ("name", "doc_type", "summary", "aliases", "attributes", "description", "file_tree"):
            if getattr(op, key) is not None:
                value = state.model_dump(include={key}, mode="json")[key]
                result.append(f"{key}: {compact(value)}")
        if op.before_seat is not None:
            # Only a character holds a seat; changing the document type away drops it.
            before_type = op.before.doc_type if op.before else None
            doc_type = before_type if before else op.doc_type or before_type
            result.append(f"seat: {op.before_seat}" if doc_type == "character" else "seat: none")
        if op.body_markdown is not None:
            result.extend((state.body_markdown or "").splitlines())
        return result

    chunks: list[str] = []
    remaining = 2000
    for line in difflib.unified_diff(lines(True), lines(False), fromfile="before", tofile="proposed", lineterm=""):
        chunks.append(line[:remaining])
        remaining -= len(line) + 1
        if remaining <= 0:
            break
    return "\n".join(chunks)


def _snippets_from_text(
    body_markdown: str, attributes: dict[str, JsonValue], patterns: Sequence[re.Pattern[str]]
) -> Iterator[Row]:
    for field, text in (("body", body_markdown), ("attributes", compact(attributes))):
        for number, line in enumerate(text.split("\n"), start=1):
            positions = [m.start() for pattern in patterns if (m := pattern.search(line))]
            if positions:
                start = max(0, min(positions) - 48)
                yield {"field": field, "line": number, "column": start, "text": line[start : start + 160]}


def _collect_snippets(
    body_markdown: str,
    attributes: dict[str, JsonValue],
    patterns: Sequence[re.Pattern[str]],
    record: Row,
    size: int,
) -> list[Row]:
    snippets: list[Row] = []
    record["snippets"] = snippets
    for snippet in _snippets_from_text(body_markdown, attributes, patterns):
        room = size - len(compact(record)) - len(compact({**snippet, "text": ""})) - 2
        if room < 8:
            break
        snippet["text"] = _prefix(snippet["text"], room)
        snippets.append(snippet)
        if len(snippets) == 3:
            break
    return snippets


def _collect_body_page(
    lines: list[str],
    start_line: int,
    start_column: int,
    max_lines: int,
    remaining: int,
    parts: list[str],
) -> tuple[list[str], int, int, int]:
    """Append numbered line fragments up to `remaining` chars and return (seen, next_line, next_col, last_col)."""
    number, column = start_line, start_column
    seen: list[str] = []
    last_column = column
    while number <= len(lines) and len(seen) < max_lines:
        prefix = f"{number}\t"
        line = lines[number - 1]
        room = remaining - len(prefix) - 1
        if room <= 0 or (seen and len(line) - column > room):
            break
        fragment = line[column : column + room]
        seen.append(fragment)
        parts.append(prefix + fragment)
        last_column = column + len(fragment)
        if last_column < len(line):
            parts[-1] += CONTINUED
            column = last_column
            break
        remaining -= len(parts[-1]) + 1
        number, column = number + 1, 0
    return seen, number, column, last_column


@dataclass(kw_only=True)
class AuthoringTools:
    view: WorkspaceView
    ledger: ReadLedger
    budget: ToolOutputBudget
    staging: StagingArea | None = None
    on_status: StatusCallback | None = None

    def _require_staging(self) -> StagingArea:
        if self.staging is None:
            raise ValidationError("Editing tools are unavailable in this mode.")
        return self.staging

    def _resolve_doc_name(self, doc: str) -> str | None:
        try:
            if self.staging is not None:
                key = self.staging.resolve_document_key(doc)
                return clip(self.staging.document_name(key), 80)
            return clip(self.view.document(doc).name, 80)
        except ValidationError:
            return None

    def _emit_doc_status(self, code: str, doc: str) -> None:
        if self.on_status is None:
            return
        name = self._resolve_doc_name(doc)
        if name:
            emit_status(self.on_status, code, {"name": name})

    async def list_folder(self, deps: TurnDeps, folder: str = "", offset: int = 0) -> str:
        """List one level by folder ID or path. An empty folder is the root. __unfiled__ holds unplaced files."""
        staging = self.staging
        if staging is not None:
            resolved, children, idx = staging.list_folder_children(folder)
            if resolved:
                self.ledger.mark_seen(resolved)

            def staged_row(key: str, size: int) -> Row:
                if key in idx.folders:
                    return fit_metadata(staging.folder_card(key, idx), size)
                doc = staging._build_document(key, index=idx)
                return fit_metadata({"kind": "file", **staging.document_card(doc)}, size)

            page = _page(children, offset, 100, self.budget.page_limit, staged_row)
            self.ledger.mark_seen(*(item["id"] for item in page["items"] if isinstance(item.get("id"), str)))
            return compact(page)

        resolved = self.view.folder(folder)
        if resolved:
            self.ledger.mark_seen(resolved)
        children = self.view.children.get(resolved, [])

        def row(key: str, size: int) -> Row:
            if key in self.view.folders:
                return fit_metadata(self.view.folder_card(key), size)
            return fit_metadata({"kind": "file", **self.view.card(self.view.entities[key])}, size)

        page = _page(children, offset, 100, self.budget.page_limit, row)
        self.ledger.mark_seen(*(item["id"] for item in page["items"] if isinstance(item.get("id"), str)))
        return compact(page)

    async def find_documents(
        self, deps: TurnDeps, query: str = "", doc_type: str = "", folder: str = "", offset: int = 0
    ) -> str:
        """Find metadata by name or alias substring, type and folder subtree. Use read_document for evidence."""
        needle = query.strip().casefold()
        if not any((needle, doc_type, folder)):
            raise ValidationError("Supply a query, doc_type or folder, or browse with list_folder.")
        staging = self.staging
        if staging is not None:
            staged_items = [
                d
                for d in staging.iter_documents(doc_type, folder)
                if any(needle in name.casefold() for name in (d.name, *d.aliases))
            ]
            page = _page(
                staged_items,
                offset,
                30,
                self.budget.page_limit,
                lambda d, size: fit_metadata(staging.document_card(d), size),
            )
            self.ledger.mark_seen(*(item["id"] for item in page["items"] if isinstance(item.get("id"), str)))
            return compact(page)

        items = [
            e
            for e in self.view.documents(doc_type, folder)
            if any(needle in name.casefold() for name in (e.name, *e.aliases))
        ]
        page = _page(items, offset, 30, self.budget.page_limit, lambda e, size: fit_metadata(self.view.card(e), size))
        self.ledger.mark_seen(*(item["id"] for item in page["items"] if isinstance(item.get("id"), str)))
        return compact(page)

    def _search_staged(
        self,
        staging: StagingArea,
        patterns: Sequence[re.Pattern[str]],
        doc_type: str,
        folder: str,
        offset: int,
    ) -> str:
        def matches(doc: StagedDocument) -> bool:
            attrs = compact(doc.attributes) if doc.attributes else ""
            return all(p.search(doc.body_markdown) or p.search(attrs) for p in patterns)

        staged_items = [d for d in staging.iter_documents(doc_type, folder) if matches(d)]

        def row(d: StagedDocument, size: int) -> Row:
            record = fit_metadata({"id": d.key, "name": clip(d.name, 80), "path": clip(d.path, 140)}, size // 2)
            record["snippets"] = _collect_snippets(d.body_markdown, d.attributes, patterns, record, size)
            return record

        page = _page(staged_items, offset, 15, self.budget.page_limit, row, last_offset=150)
        by_key = {d.key: d for d in staged_items}
        for item in page["items"]:
            doc_id = item["id"]
            self.ledger.mark_seen(doc_id)
            doc = by_key.get(doc_id)
            if doc is None or doc.is_new or doc.base_entity is None:
                continue
            for hit in item["snippets"]:
                line, column, text = hit["line"], hit["column"], hit["text"]
                span = ReadRange(line, column, line, column + len(text), field=hit["field"])
                # Keep citations grounded in the base projection rather than AI-authored text.
                excerpt = doc.base_markdown[:200] if doc.staged else text
                self.ledger.document(doc.base_entity, excerpt, span)
        return compact(page)

    async def search_text(
        self, deps: TurnDeps, query: str, doc_type: str = "", folder: str = "", offset: int = 0
    ) -> str:
        """Find documents containing every whitespace-separated term in the body or attributes. Offset <= 150."""
        words = query.split()
        if not words or offset < 0 or offset > 150:
            raise ValidationError("Supply search terms and an offset between 0 and 150.")
        patterns = [re.compile(re.escape(word), re.IGNORECASE) for word in dict.fromkeys(words)]
        if self.staging is not None:
            return self._search_staged(self.staging, patterns, doc_type, folder, offset)

        def matches(entity: Entity) -> bool:
            attrs = compact(entity.attributes) if entity.attributes else ""
            return all(p.search(entity.body_markdown) or p.search(attrs) for p in patterns)

        items = [e for e in self.view.documents(doc_type, folder) if matches(e)]

        def row(e: Entity, size: int) -> Row:
            record = fit_metadata(
                {"id": e.id, "name": clip(e.name, 80), "path": clip(self.view.path(e), 140)}, size // 2
            )
            record["snippets"] = _collect_snippets(e.body_markdown, e.attributes, patterns, record, size)
            return record

        page = _page(items, offset, 15, self.budget.page_limit, row, last_offset=150)
        for item in page["items"]:
            self.ledger.mark_seen(item["id"])
            for hit in item["snippets"]:
                line, column, text = hit["line"], hit["column"], hit["text"]
                span = ReadRange(line, column, line, column + len(text), field=hit["field"])
                self.ledger.document(self.view.entities[item["id"]], text, span)
        return compact(page)

    async def _load_read_target(
        self, doc: str
    ) -> tuple[
        str,
        str,
        dict[str, object],
        tuple[str, ...],
        dict[str, JsonValue],
        list[dict[str, object]],
        Entity | None,
        bool,
        str,
    ]:
        if self.staging is not None:
            staged_doc = await self.staging.load_document(doc)
            return (
                staged_doc.key,
                staged_doc.body_markdown,
                self.staging.document_card(staged_doc),
                staged_doc.aliases,
                staged_doc.attributes,
                outline_from_markdown(staged_doc.body_markdown),
                staged_doc.base_entity,
                not staged_doc.staged,
                staged_doc.base_markdown,
            )
        e = self.view.document(doc)
        return (
            e.id,
            e.body_markdown,
            self.view.card(e),
            e.aliases,
            e.attributes,
            outline(e),
            e,
            True,
            e.body_markdown,
        )

    def _build_read_header(
        self,
        doc_key: str,
        card: dict[str, object],
        aliases: tuple[str, ...],
        attributes: dict[str, JsonValue],
        doc_outline: list[dict[str, object]],
        limit: int,
    ) -> tuple[str, dict[str, JsonValue] | None]:
        header: dict[str, object] = {
            **card,
            "aliases": [clip(a, 80) for a in aliases[:20]],
            "attributes": attributes,
            "outline": limited_items(doc_outline, limit // 5),
        }
        header_chars = limit // 2
        if len(compact(attributes)) > header_chars // 2:
            # Keep complete values when possible. search_text can still locate text inside large attributes.
            header["attributes"] = dict(limited_items(attributes.items(), header_chars // 2))
            header["truncated"] = True
        fitted = fit_metadata(header, header_chars)
        attrs_out = fitted.get("attributes")
        disclosed_attrs = attrs_out if isinstance(attrs_out, dict) and attrs_out else None
        self.ledger.mark_header_read(doc_key)
        return compact(fitted), disclosed_attrs

    async def read_document(
        self, deps: TurnDeps, doc: str, start_line: int = 1, max_lines: int = 200, start_column: int = 0
    ) -> str:
        """Read numbered Markdown by document ID, path or unique name. Follow the returned line and column cursor."""
        (
            doc_key,
            body_markdown,
            card,
            aliases,
            attributes,
            doc_outline,
            base_entity,
            is_base_view,
            base_markdown,
        ) = await self._load_read_target(doc)
        if self.on_status is not None and isinstance(card.get("name"), str) and card["name"]:
            emit_status(self.on_status, "reading_document", {"name": clip(card["name"], 80)})
        lines: list[str] = body_markdown.split("\n") if body_markdown else []
        if not 1 <= start_line <= max(1, len(lines)) or max_lines < 1 or start_column < 0:
            raise ValidationError("Use a valid one-based start_line, positive max_lines and nonnegative start_column.")
        if start_column and (not lines or start_column >= len(lines[start_line - 1])):
            raise ValidationError("The column is beyond the requested line.")
        limit = self.budget.page_limit
        parts: list[str] = []
        disclosed_attrs: dict[str, JsonValue] | None = None
        if start_line == 1 and start_column == 0:
            header_json, disclosed_attrs = self._build_read_header(
                doc_key, card, aliases, attributes, doc_outline, limit
            )
            parts.append(header_json)

        self.ledger.mark_seen(doc_key)
        self.ledger.docs_read.add(doc_key)

        seen, number, column, last_column = _collect_body_page(
            lines,
            start_line,
            start_column,
            min(max_lines, 200),
            limit - sum(len(part) + 1 for part in parts) - 80,
            parts,
        )
        if lines and number <= len(lines) and (number, column) == (start_line, start_column):
            raise RuntimeError("read_document cursor did not advance within the page budget")

        if seen:
            self.ledger.record_body_lines(doc_key, start_line, start_column, seen, is_base=is_base_view)
            if base_entity is not None:
                excerpt = "\n".join(seen) if is_base_view else base_markdown[:200]
                self.ledger.document(
                    base_entity,
                    excerpt,
                    ReadRange(start_line, start_column, start_line + len(seen) - 1, last_column),
                )
        if disclosed_attrs and base_entity is not None:
            attrs_text = compact(base_entity.attributes if not is_base_view else disclosed_attrs)
            if attrs_text:
                self.ledger.document(
                    base_entity,
                    attrs_text,
                    ReadRange(1, 0, 1, len(attrs_text), field="attributes"),
                )
        parts.append(
            f"Continue at start_line={number} start_column={column}" if number <= len(lines) else "End of document"
        )
        return "\n".join(parts)

    async def get_proposal(self, deps: TurnDeps, id: str, offset: int = 0) -> str:
        """Inspect a proposal in this request's history. Page through changes with offset and next_offset."""
        proposal = await self.view.proposal(id)
        limit = self.budget.page_limit
        header = fit_metadata({"id": id, "status": proposal.status, "summary": clip(proposal.summary, 300)}, limit // 3)

        def row(op: Operation, size: int) -> Row:
            change = fit_metadata(change_card(op), size // 2)
            change["diff"] = _prefix(_diff(op), size - len(compact(change)) - 12)
            return change

        return compact(_page(proposal.operations, offset, 30, limit, row, header=header))

    # ------------------------------------------------------------------
    # Staging write tools (progressive edit mode only)
    # ------------------------------------------------------------------

    async def edit_document(
        self,
        deps: TurnDeps,
        doc: str,
        old_string: str | None = None,
        new_string: str | None = None,
        replace_all: bool = False,
        edits: list[TextEdit] | None = None,
    ) -> str:
        """Replace exact anchored text in a staged document. Supply old_string/new_string or an atomic edits list."""
        staging = self._require_staging()
        self._emit_doc_status("editing_document", doc)
        if edits is not None:
            if old_string is not None or new_string is not None:
                raise ValidationError("Supply either old_string/new_string or edits, not both.")
            batch = [e if isinstance(e, TextEdit) else TextEdit.model_validate(e) for e in edits]
        else:
            if old_string is None or new_string is None:
                raise ValidationError("Supply old_string and new_string, or an edits list.")
            batch = [TextEdit(old_string=old_string, new_string=new_string, replace_all=replace_all)]
        return await staging.edit_document(doc, batch, ledger=self.ledger, page_limit=self.budget.page_limit)

    async def insert_text(self, deps: TurnDeps, doc: str, text: str, position: str = "end") -> str:
        """Insert Markdown at start, end, after_heading:<h>, before_heading:<h>, or end_of_section:<h>."""
        staging = self._require_staging()
        self._emit_doc_status("editing_document", doc)
        return await staging.insert_text(doc, text, position, ledger=self.ledger, page_limit=self.budget.page_limit)

    async def write_document(self, deps: TurnDeps, doc: str, content: str) -> str:
        """Replace the full body of a newly created or short (<=8,000 chars, fully read) document."""
        staging = self._require_staging()
        self._emit_doc_status("editing_document", doc)
        return await staging.write_document(doc, content, ledger=self.ledger, page_limit=self.budget.page_limit)

    async def create_document(
        self,
        deps: TurnDeps,
        name: str,
        doc_type: str = "text",
        content: str = "",
        folder: str = "",
        summary: str = "",
        aliases: list[str] | None = None,
        attributes: dict[str, JsonValue] | None = None,
    ) -> str:
        """Create a staged document and return its temporary ID (new:N) for follow-up edits or links."""
        staging = self._require_staging()
        if self.on_status is not None and name.strip():
            emit_status(self.on_status, "creating_document", {"name": clip(name.strip(), 80)})
        return staging.create_document(
            name=name,
            doc_type=doc_type,
            content=content,
            folder=folder,
            summary=summary,
            aliases=aliases or (),
            attributes=attributes,
            ledger=self.ledger,
            page_limit=self.budget.page_limit,
        )

    async def set_document_fields(
        self,
        deps: TurnDeps,
        doc: str,
        name: str | None = None,
        doc_type: str | None = None,
        summary: str | None = None,
        aliases: list[str] | None = None,
        attributes: dict[str, JsonValue] | None = None,
    ) -> str:
        """Update document metadata or merge-patch attributes (set a key to null to remove it)."""
        staging = self._require_staging()
        self._emit_doc_status("updating_document", doc)
        return staging.set_document_fields(
            doc,
            name=name,
            doc_type=doc_type,
            summary=summary,
            aliases=aliases,
            attributes=attributes,
            ledger=self.ledger,
            page_limit=self.budget.page_limit,
        )

    async def edit_tree(self, deps: TurnDeps, operations: list[TreeOperationInput]) -> str:
        """Atomically create, rename or delete empty folders and move inspected items in the staged directory."""
        staging = self._require_staging()
        parsed = [
            op if isinstance(op, TreeOperationInput) else TreeOperationInput.model_validate(op) for op in operations
        ]
        return staging.edit_tree(parsed, ledger=self.ledger, page_limit=self.budget.page_limit)

    async def set_workspace_fields(
        self, deps: TurnDeps, name: str | None = None, description: str | None = None
    ) -> str:
        """Stage changes to the current world or module name and description."""
        staging = self._require_staging()
        return staging.set_workspace_fields(name=name, description=description, page_limit=self.budget.page_limit)

    async def view_changes(self, deps: TurnDeps, doc: str = "", offset: int = 0) -> str:
        """Review all staged changes or inspect a paged unified diff for one staged document."""
        staging = self._require_staging()
        if doc:
            self._emit_doc_status("reviewing_changes", doc)
        return staging.view_changes(doc, offset=offset, page_limit=self.budget.page_limit)

    async def discard_changes(self, deps: TurnDeps, doc: str) -> str:
        """Discard all staged changes for one document and restore its base state."""
        staging = self._require_staging()
        self._emit_doc_status("discarding_changes", doc)
        return staging.discard_changes(doc, ledger=self.ledger)

    # ------------------------------------------------------------------
    # Legacy static compatibility tools (retained per design §3.7 for
    # explicit context_strategy="static"; never exposed in progressive mode).
    # ------------------------------------------------------------------

    async def search_wiki(self, deps: TurnDeps, query: str = "", offset: int = 0) -> str:
        """Compatibility search for static prompts. Offset counts results."""
        needle = query.strip().casefold()
        items = [e for e in self.view.entities.values() if needle in (e.name + legacy_excerpt(e)).casefold()]

        def row(e: Entity, size: int) -> Row:
            record = fit_metadata({"id": e.id, "kind": "entity", "label": clip(e.name, 120)}, size // 2)
            record["excerpt"] = _prefix(legacy_excerpt(e)[:600], size - len(compact(record)) - 15)
            return record

        page = _page(items, offset, 20, self.budget.page_limit - 55, row)
        for item in page["items"]:
            e = self.view.entities[item["id"]]
            text = item["excerpt"].partition("\nBody:\n")[2]
            if text:
                self.ledger.document(e, text, ReadRange(1, 0, text.count("\n") + 1, len(text.rsplit("\n", 1)[-1])))
        more = (
            f"Total matches: {page['total']}. Next offset={page['next_offset']}."
            if page["next_offset"] is not None
            else "End of list."
        )
        return compact(page["items"]) + "\n" + more

    async def read_wiki(self, deps: TurnDeps, id: str, offset: int = 0) -> str:
        """Compatibility read by ID and character offset in the static source."""
        if offset < 0:
            raise ValidationError("Offset must be nonnegative")
        e = self.view.document(id)
        source = legacy_excerpt(e)
        citation = Citation(id=e.id, label=clip(e.name, 80), kind="entity", excerpt="")
        packet = fit_metadata(citation.model_dump(), self.budget.page_limit // 2)
        excerpt = _prefix(
            source[offset : offset + self.budget.page_limit], self.budget.page_limit - len(compact(packet)) - 64
        )
        end = offset + len(excerpt)
        start_body = len(source) - len(e.body_markdown)
        if end > max(start_body, offset):
            text = source[max(start_body, offset) : end]
            start = max(start_body, offset) - start_body
            n = 1 + e.body_markdown.count("\n", 0, start)
            col = start - (e.body_markdown.rfind("\n", 0, start) + 1)
            self.ledger.document(
                e,
                text,
                ReadRange(
                    n, col, n + text.count("\n"), len(text.rsplit("\n", 1)[-1]) if "\n" in text else col + len(text)
                ),
            )
        more = f"Continue at offset={end}." if end < len(source) else "End of document."
        return compact({**packet, "excerpt": excerpt}) + "\n" + more

    def library(self, *, legacy: bool = False, edit: bool = False) -> tuple[LoopTool, ...]:
        tools: list[LoopTool] = [
            define_tool(self.list_folder, status=status_message("finding_documents")),
            define_tool(self.find_documents, status=status_message("finding_documents")),
            define_tool(self.search_text, status=status_message("finding_documents")),
            define_tool(self.read_document, status=status_message("reading_document")),
            define_tool(self.get_proposal, status=status_message("reading_proposal")),
        ]
        if edit:
            tools.extend(
                (
                    define_tool(self.edit_document, status=status_message("editing_document")),
                    define_tool(self.insert_text, status=status_message("editing_document")),
                    define_tool(self.write_document, status=status_message("editing_document")),
                    define_tool(self.create_document, status=status_message("creating_document")),
                    define_tool(self.set_document_fields, status=status_message("updating_document")),
                    define_tool(self.edit_tree, status=status_message("organizing_directory")),
                    define_tool(self.set_workspace_fields, status=status_message("updating_workspace")),
                    define_tool(self.view_changes, status=status_message("reviewing_changes")),
                    define_tool(self.discard_changes, status=status_message("discarding_changes")),
                )
            )
        if legacy:
            tools.extend(
                (
                    define_tool(self.search_wiki, status=status_message("finding_documents")),
                    define_tool(self.read_wiki, status=status_message("reading_document")),
                )
            )
        return tuple(tools)


TOOL_NAMES = check_tool_names(
    fn.__name__
    for fn in (
        AuthoringTools.list_folder,
        AuthoringTools.find_documents,
        AuthoringTools.search_text,
        AuthoringTools.read_document,
        AuthoringTools.get_proposal,
        AuthoringTools.edit_document,
        AuthoringTools.insert_text,
        AuthoringTools.write_document,
        AuthoringTools.create_document,
        AuthoringTools.set_document_fields,
        AuthoringTools.edit_tree,
        AuthoringTools.set_workspace_fields,
        AuthoringTools.view_changes,
        AuthoringTools.discard_changes,
        AuthoringTools.search_wiki,
        AuthoringTools.read_wiki,
    )
)
