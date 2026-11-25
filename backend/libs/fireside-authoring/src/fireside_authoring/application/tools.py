"""Paged reads from the snapshot captured for one authoring request."""

from __future__ import annotations

import difflib
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from fireside_agents.loop import LoopTool
from fireside_agents.tools import ToolOutputBudget, TurnDeps, check_tool_names, define_tool
from fireside_kernel.errors import ValidationError
from fireside_world.domain.model import Entity

from fireside_authoring.application.workspace import (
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
from fireside_authoring.domain.model import Citation, Operation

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


def _snippets(entity: Entity, patterns: Sequence[re.Pattern[str]]) -> Iterator[Row]:
    for field, text in (("body", entity.body_markdown), ("attributes", compact(entity.attributes))):
        for number, line in enumerate(text.split("\n"), start=1):
            positions = [m.start() for pattern in patterns if (m := pattern.search(line))]
            if positions:
                start = max(0, min(positions) - 48)
                yield {"field": field, "line": number, "column": start, "text": line[start : start + 160]}


@dataclass(kw_only=True)
class AuthoringTools:
    view: WorkspaceView
    ledger: ReadLedger
    budget: ToolOutputBudget

    async def list_folder(self, deps: TurnDeps, folder: str = "", offset: int = 0) -> str:
        """List one level by folder ID or path. An empty folder is the root. __unfiled__ holds unplaced files."""
        children = self.view.children.get(self.view.folder(folder), [])

        def row(key: str, size: int) -> Row:
            if key in self.view.folders:
                return fit_metadata(self.view.folder_card(key), size)
            return fit_metadata({"kind": "file", **self.view.card(self.view.entities[key])}, size)

        return compact(_page(children, offset, 100, self.budget.page_limit, row))

    async def find_documents(
        self, deps: TurnDeps, query: str = "", doc_type: str = "", folder: str = "", offset: int = 0
    ) -> str:
        """Find metadata by name or alias substring, type and folder subtree. Use read_document for evidence."""
        needle = query.strip().casefold()
        if not any((needle, doc_type, folder)):
            raise ValidationError("Supply a query, doc_type or folder, or browse with list_folder.")
        items = [
            e
            for e in self.view.documents(doc_type, folder)
            if any(needle in name.casefold() for name in (e.name, *e.aliases))
        ]
        return compact(
            _page(items, offset, 30, self.budget.page_limit, lambda e, size: fit_metadata(self.view.card(e), size))
        )

    async def search_text(
        self, deps: TurnDeps, query: str, doc_type: str = "", folder: str = "", offset: int = 0
    ) -> str:
        """Find documents containing every whitespace-separated term in the body or attributes. Offset <= 150."""
        words = query.split()
        if not words or offset < 0 or offset > 150:
            raise ValidationError("Supply search terms and an offset between 0 and 150.")
        patterns = [re.compile(re.escape(word), re.IGNORECASE) for word in dict.fromkeys(words)]

        def matches(entity: Entity) -> bool:
            attrs = compact(entity.attributes) if entity.attributes else ""
            return all(p.search(entity.body_markdown) or p.search(attrs) for p in patterns)

        items = [e for e in self.view.documents(doc_type, folder) if matches(e)]

        def row(e: Entity, size: int) -> Row:
            record = fit_metadata(
                {"id": e.id, "name": clip(e.name, 80), "path": clip(self.view.path(e), 140)}, size // 2
            )
            snippets: list[Row] = []
            record["snippets"] = snippets
            for snippet in _snippets(e, patterns):
                room = size - len(compact(record)) - len(compact({**snippet, "text": ""})) - 2
                if room < 8:
                    break
                snippet["text"] = _prefix(snippet["text"], room)
                snippets.append(snippet)
                if len(snippets) == 3:
                    break
            return record

        page = _page(items, offset, 15, self.budget.page_limit, row, last_offset=150)
        for item in page["items"]:
            for hit in item["snippets"]:
                line, column, text = hit["line"], hit["column"], hit["text"]
                span = ReadRange(line, column, line, column + len(text), field=hit["field"])
                self.ledger.document(self.view.entities[item["id"]], text, span)
        return compact(page)

    async def read_document(
        self, deps: TurnDeps, doc: str, start_line: int = 1, max_lines: int = 200, start_column: int = 0
    ) -> str:
        """Read numbered Markdown by document ID, path or unique name. Follow the returned line and column cursor."""
        e = self.view.document(doc)
        lines: list[str] = e.body_markdown.split("\n") if e.body_markdown else []
        if not 1 <= start_line <= max(1, len(lines)) or max_lines < 1 or start_column < 0:
            raise ValidationError("Use a valid one-based start_line, positive max_lines and nonnegative start_column.")
        if start_column and (not lines or start_column >= len(lines[start_line - 1])):
            raise ValidationError("The column is beyond the requested line.")
        limit = self.budget.page_limit
        parts: list[str] = []
        if start_line == 1 and start_column == 0:
            header = {
                **self.view.card(e),
                "aliases": [clip(a, 80) for a in e.aliases[:20]],
                "attributes": e.attributes,
                "outline": limited_items(outline(e), limit // 5),
            }
            header_chars = limit // 2
            if len(compact(e.attributes)) > header_chars // 2:
                # Keep complete values when possible. search_text can still locate text inside large attributes.
                header["attributes"] = dict(limited_items(e.attributes.items(), header_chars // 2))
                header["truncated"] = True
            parts.append(compact(fit_metadata(header, header_chars)))

        # Reserve the navigation line and continuation marker. A long physical line keeps its number across pages.
        remaining = limit - sum(len(part) + 1 for part in parts) - 80
        number, column = start_line, start_column
        seen: list[str] = []
        last_column = column
        while number <= len(lines) and len(seen) < min(max_lines, 200):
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
        if seen:
            self.ledger.document(
                e, "\n".join(seen), ReadRange(start_line, start_column, start_line + len(seen) - 1, last_column)
            )
        if number <= len(lines):
            parts.append(f"Continue at start_line={number} start_column={column}")
        else:
            parts.append("End of document")
        return "\n".join(parts)

    async def get_proposal(self, deps: TurnDeps, id: str, offset: int = 0) -> str:
        """Inspect a proposal in this request's history. Page through changes with offset and next_offset."""
        proposal = self.view.proposals.get(id)
        if proposal is None:
            raise ValidationError("The proposal is outside this request's history.")
        limit = self.budget.page_limit
        header = fit_metadata({"id": id, "status": proposal.status, "summary": clip(proposal.summary, 300)}, limit // 3)

        def row(op: Operation, size: int) -> Row:
            change = fit_metadata(change_card(op), size // 2)
            change["diff"] = _prefix(_diff(op), size - len(compact(change)) - 12)
            return change

        return compact(_page(proposal.operations, offset, 30, limit, row, header=header))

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

    def library(self, *, legacy: bool = False) -> tuple[LoopTool, ...]:
        tools = (
            define_tool(self.list_folder, status="Finding documents"),
            define_tool(self.find_documents, status="Finding documents"),
            define_tool(self.search_text, status="Finding documents"),
            define_tool(self.read_document, status="Reading document"),
            define_tool(self.get_proposal, status="Reading proposal"),
        )
        if legacy:
            return (
                *tools,
                define_tool(self.search_wiki, status="Finding documents"),
                define_tool(self.read_wiki, status="Reading document"),
            )
        return tools


TOOL_NAMES = check_tool_names(
    fn.__name__
    for fn in (
        AuthoringTools.list_folder,
        AuthoringTools.find_documents,
        AuthoringTools.search_text,
        AuthoringTools.read_document,
        AuthoringTools.get_proposal,
        AuthoringTools.search_wiki,
        AuthoringTools.read_wiki,
    )
)
