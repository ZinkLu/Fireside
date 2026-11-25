"""Pure text, Markdown, field validation, and diff helpers for the authoring staging area."""

from __future__ import annotations

import difflib
import re
from collections.abc import Sequence
from typing import cast

from fireside_docs.domain.document import DocumentNode
from fireside_kernel.errors import ValidationError
from fireside_kernel.text import normalize_name
from fireside_world.domain.doc_schemas import DocumentTypeSchema
from fireside_world.domain.model import Entity
from pydantic import BaseModel, ConfigDict, JsonValue

from fireside_authoring.application.workspace import ReadLedger, clip, compact

_LINE_PREFIX_RE = re.compile(r"(?m)^\s*\d+\t")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")


class TextEdit(BaseModel):
    """One anchored text replacement inside a document."""

    model_config = ConfigDict(extra="forbid")
    old_string: str
    new_string: str
    replace_all: bool = False


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def merge_patch(target: dict[str, JsonValue], patch: dict[str, JsonValue]) -> dict[str, JsonValue]:
    result = dict(target)
    for key, value in patch.items():
        if value is None:
            result.pop(key, None)
        elif isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = merge_patch(cast("dict[str, JsonValue]", result[key]), value)
        elif isinstance(value, dict):
            result[key] = merge_patch({}, value)
        else:
            result[key] = value
    return result


def validate_doc_name_and_aliases(name: str, aliases: Sequence[str]) -> tuple[str, tuple[str, ...]]:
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


def validate_attributes_schema(definition: DocumentTypeSchema, attributes: dict[str, JsonValue]) -> None:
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


def extract_wiki_links(node: DocumentNode) -> tuple[set[str], list[str]]:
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


def headings_with_lines(body: str) -> list[tuple[int, int, str]]:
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


def outline_from_markdown(body: str) -> list[dict[str, object]]:
    headings: list[dict[str, object]] = []
    for line_no, _level, text in headings_with_lines(body):
        headings.append({"line": line_no, "heading": clip(text, 100)})
        if len(headings) == 60:
            break
    return headings


def join_blocks(*parts: str) -> str:
    non_empty = [p.strip("\n") for p in parts if p.strip("\n")]
    return "\n\n".join(non_empty)


def score_candidate(chunk_norm: str, needle_norm: str, needle_fold: str) -> float:
    chunk_fold = chunk_norm.casefold()
    if needle_norm == chunk_norm:
        return 0.99
    if needle_fold == chunk_fold:
        return 0.95
    if needle_fold in chunk_fold:
        return 0.85
    return difflib.SequenceMatcher(None, needle_fold, chunk_fold).ratio()


def pick_non_overlapping(scored: list[tuple[float, int, int, int, str]], limit: int) -> list[tuple[int, int, str]]:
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


def find_closest_matches(body: str, needle: str, *, limit: int = 3) -> list[tuple[int, int, str]]:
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
            ratio = score_candidate(chunk_norm, needle_norm, needle_fold)
            if ratio >= 0.35:
                scored.append((ratio, abs(win - window), i + 1, i + win, clip(chunk, 180)))
    return pick_non_overlapping(scored, limit)


def normalization_notice(written: str, canonical: str) -> str | None:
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


def edit_notices(written: str, canonical: str, unresolved: Sequence[str]) -> list[str]:
    notices: list[str] = []
    if norm_notice := normalization_notice(written, canonical):
        notices.append(norm_notice)
    for link in unresolved[:5]:
        notices.append(f"[links] [[{link}]] does not match any document and will stay unresolved.")
    return notices


def changed_line_window(old_md: str, new_md: str) -> tuple[int, int]:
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


def format_edit_echo(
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


def validate_edit_batch(edits: Sequence[TextEdit], max_single_write_chars: int) -> int:
    total_added = 0
    for idx, item in enumerate(edits, start=1):
        prefix = f"Edit #{idx}: " if len(edits) > 1 else ""
        if not item.old_string:
            raise ValidationError(f"{prefix}old_string cannot be empty. Use insert_text to insert new content.")
        if item.old_string == item.new_string:
            raise ValidationError(f"{prefix}old_string and new_string are identical.")
        if len(item.new_string) > max_single_write_chars:
            raise ValidationError(
                f"{prefix}new_string exceeds {max_single_write_chars:,} chars. Split long additions using insert_text."
            )
        total_added += len(item.new_string)
    return total_added


def locate_edit_matches(doc_name: str, working_md: str, item: TextEdit, prefix: str) -> list[int]:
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
        candidates = find_closest_matches(working_md, item.old_string)
        lines_msg = [f'{prefix}old_string not found in "{doc_name}".']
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


def apply_edit_step(
    doc_key: str,
    doc_name: str,
    is_new: bool,
    working_md: str,
    item: TextEdit,
    prefix: str,
    ledger: ReadLedger,
) -> tuple[str, int, int, int]:
    positions = locate_edit_matches(doc_name, working_md, item, prefix)
    if not is_new:
        for match_start in positions:
            unread = ledger.unread_span(doc_key, working_md, match_start, match_start + len(item.old_string))
            if unread is not None:
                u_start, u_end = unread
                raise ValidationError(
                    f'{prefix}Lines {u_start}–{u_end} of "{doc_name}" have not been read in this reply. '
                    f'Call read_document(doc="{doc_key}", start_line={u_start}) first.'
                )
    next_md = (
        working_md.replace(item.old_string, item.new_string)
        if item.replace_all
        else working_md.replace(item.old_string, item.new_string, 1)
    )
    count = len(positions) if item.replace_all else 1
    ledger.shift_after_edit(doc_key, working_md, next_md)
    return next_md, count, count * len(item.new_string), count * len(item.old_string)


def insert_at_heading(body: str, text: str, prefix: str, heading: str, doc_name: str) -> str:
    if not heading:
        raise ValidationError(f"Specify a heading after {prefix!r}.")
    headings = headings_with_lines(body)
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
        return join_blocks("\n".join(lines[: line_no - 1]), text, "\n".join(lines[line_no - 1 :]))
    if prefix == "after_heading:":
        return join_blocks("\n".join(lines[:line_no]), text, "\n".join(lines[line_no:]))
    next_line = next((ln for ln, lvl, _ in headings[match_idx + 1 :] if lvl <= level), None)
    if next_line is None:
        return join_blocks(body, text)
    return join_blocks("\n".join(lines[: next_line - 1]), text, "\n".join(lines[next_line - 1 :]))


def apply_insert(body: str, text: str, position: str, doc_name: str) -> str:
    if position == "start":
        return join_blocks(text, body)
    if position == "end":
        return join_blocks(body, text)
    for prefix in ("after_heading:", "before_heading:", "end_of_section:"):
        if position.startswith(prefix):
            return insert_at_heading(body, text, prefix, position[len(prefix) :].strip(), doc_name)
    raise ValidationError(
        "Invalid position. Use 'start', 'end', 'after_heading:<heading>', "
        "'before_heading:<heading>', or 'end_of_section:<heading>'."
    )


def document_diff_lines(
    *,
    path: str,
    base_entity: Entity | None,
    name: str,
    doc_type: str,
    summary: str,
    aliases: tuple[str, ...],
    attributes: dict[str, JsonValue],
    base_markdown: str,
    body_markdown: str,
) -> list[str]:
    before_lines: list[str] = []
    after_lines: list[str] = []
    for label, before_val, after_val in (
        ("name", base_entity.name if base_entity else None, name),
        ("doc_type", base_entity.doc_type if base_entity else None, doc_type),
        ("summary", base_entity.summary if base_entity else None, summary),
        ("aliases", list(base_entity.aliases) if base_entity else None, list(aliases)),
        ("attributes", base_entity.attributes if base_entity else None, attributes),
    ):
        if before_val != after_val:
            if before_val is not None:
                before_lines.append(f"{label}: {compact(before_val)}")
            after_lines.append(f"{label}: {compact(after_val)}")
    if base_markdown != body_markdown:
        before_lines.extend(base_markdown.splitlines())
        after_lines.extend(body_markdown.splitlines())
    return list(
        difflib.unified_diff(
            before_lines,
            after_lines,
            fromfile=f"a/{path}",
            tofile=f"b/{path}",
            lineterm="",
        )
    )


__all__ = [
    "TextEdit",
    "apply_edit_step",
    "apply_insert",
    "changed_line_window",
    "document_diff_lines",
    "edit_notices",
    "extract_wiki_links",
    "find_closest_matches",
    "format_edit_echo",
    "headings_with_lines",
    "insert_at_heading",
    "join_blocks",
    "locate_edit_matches",
    "merge_patch",
    "normalization_notice",
    "outline_from_markdown",
    "pick_non_overlapping",
    "score_candidate",
    "validate_attributes_schema",
    "validate_doc_name_and_aliases",
    "validate_edit_batch",
]
