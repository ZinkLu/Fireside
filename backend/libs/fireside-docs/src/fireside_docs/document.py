"""Shared ProseMirror/Tiptap document AST and lossless Markdown codec.

Python (`fireside-docs`) and TypeScript (`@fireside/ui`) share this exact node and
mark vocabulary so documents imported from Markdown or mutated on the server match
the live Loro-ProseMirror editor tree.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace

from fireside_kernel.errors import ValidationError
from fireside_kernel.front_matter import normalize_newlines
from fireside_kernel.text import normalize_name
from markdown_it import MarkdownIt
from markdown_it.rules_inline import StateInline
from markdown_it.token import Token
from pydantic import JsonValue

ALLOWED_BLOCKS = frozenset(
    {
        "paragraph",
        "heading",
        "blockquote",
        "bulletList",
        "orderedList",
        "codeBlock",
        "horizontalRule",
        "table",
        "sourceBlock",
    }
)
ALLOWED_NODES = ALLOWED_BLOCKS | frozenset(
    {
        "doc",
        "listItem",
        "tableRow",
        "tableHeader",
        "tableCell",
        "text",
        "hardBreak",
        "wikiReference",
    }
)
ALLOWED_MARKS = frozenset({"bold", "italic", "code", "link"})
MARK_ORDER: Mapping[str, int] = {"bold": 0, "italic": 1, "code": 2, "link": 3}

_ALLOWED_HREF = re.compile(r"^(https?://|wiki:)", re.IGNORECASE)
_WIKI_INLINE = re.compile(r"^\[\[([^\]\n]+)\]\]")
_FENCE_STRIP = re.compile(r"(`{3,}|~{3,})[^\n]*\n[\s\S]*?\n\1")
_CODE_SPAN_STRIP = re.compile(r"`+[^`]*`+")
_NEEDS_SOURCE = re.compile(
    r"<!--|</?[a-z][^>]*>|!\[|^\s*[-+*] \[[ xX]\]|^\s*\[[^\]]+\]:",
    re.IGNORECASE | re.MULTILINE,
)
_REF_DEFINITION = re.compile(r"^\s*\[[^\]]+\]:", re.MULTILINE)


@dataclass(frozen=True)
class DocumentMark:
    type: str
    attrs: tuple[tuple[str, JsonValue], ...] = ()

    @classmethod
    def from_dict(cls, raw: Mapping[str, object]) -> DocumentMark:
        mark_type = raw.get("type")
        if not isinstance(mark_type, str) or mark_type not in ALLOWED_MARKS:
            raise ValidationError(f"Unsupported document mark: {mark_type!r}")
        raw_attrs = raw.get("attrs")
        if raw_attrs is None:
            attrs: tuple[tuple[str, JsonValue], ...] = ()
        elif isinstance(raw_attrs, Mapping):
            attrs = tuple(sorted((str(k), _clean_json_value(v)) for k, v in raw_attrs.items() if v is not None))
        else:
            raise ValidationError("Invalid mark attributes")
        if mark_type == "link":
            href = dict(attrs).get("href")
            if not isinstance(href, str) or not _ALLOWED_HREF.match(href):
                raise ValidationError("Disallowed link href")
            attrs = (("href", href),)
        else:
            attrs = ()
        return cls(type=mark_type, attrs=attrs)

    def attr_dict(self) -> dict[str, JsonValue]:
        return dict(self.attrs)

    def to_dict(self) -> dict[str, JsonValue]:
        if self.attrs:
            return {"type": self.type, "attrs": dict(self.attrs)}
        return {"type": self.type}


@dataclass(frozen=True)
class DocumentNode:
    type: str
    text: str | None = None
    attrs: tuple[tuple[str, JsonValue], ...] = ()
    content: tuple[DocumentNode, ...] = ()
    marks: tuple[DocumentMark, ...] = field(default=())

    def attr(self, key: str, default: JsonValue = None) -> JsonValue:
        for k, v in self.attrs:
            if k == key:
                return v
        return default

    def attr_dict(self) -> dict[str, JsonValue]:
        return dict(self.attrs)

    def to_dict(self) -> dict[str, JsonValue]:
        out: dict[str, JsonValue] = {"type": self.type}
        if self.text is not None:
            out["text"] = self.text
        if self.attrs:
            out["attrs"] = dict(self.attrs)
        if self.content:
            out["content"] = [child.to_dict() for child in self.content]
        if self.marks:
            out["marks"] = [mark.to_dict() for mark in self.marks]
        return out


@dataclass(frozen=True, kw_only=True)
class DocumentLinkTarget:
    """One document entry in a container's link resolution catalog."""

    entity_id: str
    name: str
    folder: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()

    @property
    def path(self) -> str:
        return "/".join((*self.folder, self.name))


class LinkCatalog:
    """Resolve Obsidian-style path/name/alias references and disambiguate duplicate names."""

    def __init__(self, entries: Sequence[DocumentLinkTarget]) -> None:
        self._by_id: dict[str, DocumentLinkTarget] = {e.entity_id: e for e in entries}
        self._name_counts: Counter[str] = Counter(normalize_name(e.name) for e in entries)
        self._by_path: dict[str, DocumentLinkTarget] = {_normalize_path(e.path): e for e in entries}
        self._by_folder_name: dict[tuple[tuple[str, ...], str], DocumentLinkTarget] = {
            (tuple(normalize_name(p) for p in e.folder), normalize_name(e.name)): e for e in entries
        }
        by_name: dict[str, list[DocumentLinkTarget]] = {}
        by_alias: dict[str, list[DocumentLinkTarget]] = {}
        for entry in entries:
            by_name.setdefault(normalize_name(entry.name), []).append(entry)
            for alias in entry.aliases:
                norm = normalize_name(alias)
                if norm:
                    by_alias.setdefault(norm, []).append(entry)
        self._unique_name: dict[str, DocumentLinkTarget] = {k: v[0] for k, v in by_name.items() if len(v) == 1}
        self._unique_alias: dict[str, DocumentLinkTarget] = {k: v[0] for k, v in by_alias.items() if len(v) == 1}

    def get(self, entity_id: str) -> DocumentLinkTarget | None:
        return self._by_id.get(entity_id)

    def is_name_unique(self, name: str) -> bool:
        return self._name_counts.get(normalize_name(name), 0) <= 1

    def canonical_target(self, entity_id: str) -> str | None:
        entry = self._by_id.get(entity_id)
        if entry is None:
            return None
        return entry.name if self.is_name_unique(entry.name) else entry.path

    def resolve(self, raw_target: str, *, current_folder: tuple[str, ...] = ()) -> DocumentLinkTarget | None:
        cleaned = raw_target.strip()
        if not cleaned:
            return None
        norm_path = _normalize_path(cleaned)
        if norm_path in self._by_path:
            return self._by_path[norm_path]
        if "/" in cleaned:
            return None
        norm_folder = tuple(normalize_name(p) for p in current_folder)
        same_folder = self._by_folder_name.get((norm_folder, norm_path))
        if same_folder is not None:
            return same_folder
        if norm_path in self._unique_name:
            return self._unique_name[norm_path]
        return self._unique_alias.get(norm_path)


def _normalize_path(path: str) -> str:
    parts = [normalize_name(seg) for seg in path.strip().strip("/").split("/") if seg.strip()]
    return "/".join(parts)


def _default_wiki_label(target: str) -> str:
    if "/" not in target:
        return target
    tail = target.rsplit("/", 1)[-1].strip()
    return tail or target


def _wiki_attrs(target: str, entity_id: str | None = None) -> tuple[tuple[str, JsonValue], ...]:
    if entity_id:
        return (("entityId", entity_id), ("target", target))
    return (("target", target),)


def _clean_json_value(value: object) -> JsonValue:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Mapping):
        return {str(k): _clean_json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean_json_value(v) for v in value]
    raise ValidationError(f"Unsupported JSON value: {type(value).__name__}")


def _normalize_marks(marks: Iterable[DocumentMark]) -> tuple[DocumentMark, ...]:
    by_type: dict[str, DocumentMark] = {}
    for mark in marks:
        if mark.type in ALLOWED_MARKS:
            by_type[mark.type] = mark
    return tuple(sorted(by_type.values(), key=lambda m: MARK_ORDER.get(m.type, 99)))


def _as_int(value: JsonValue) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def _normalize_table_cell_attrs(cleaned: Mapping[str, JsonValue]) -> tuple[tuple[str, JsonValue], ...]:
    out: dict[str, JsonValue] = {}
    for key in ("colspan", "rowspan"):
        val = _as_int(cleaned.get(key))
        if val is not None and val > 1:
            out[key] = val
    return tuple(sorted(out.items()))


def _normalize_wiki_attrs(cleaned: Mapping[str, JsonValue]) -> tuple[tuple[str, JsonValue], ...]:
    target = cleaned.get("target")
    entity_id = cleaned.get("entityId")
    target_str = target if isinstance(target, str) else ""
    entity_str = entity_id.strip() if isinstance(entity_id, str) and entity_id.strip() else None
    return _wiki_attrs(target_str, entity_str)


def _normalize_attrs(node_type: str, raw: Mapping[str, object] | None) -> tuple[tuple[str, JsonValue], ...]:
    if not raw:
        return (("level", 1),) if node_type == "heading" else ()
    cleaned = {k: _clean_json_value(v) for k, v in raw.items() if v is not None}
    if node_type == "heading":
        level = _as_int(cleaned.get("level", 1))
        return (("level", level if level is not None and 1 <= level <= 6 else 1),)
    if node_type == "orderedList":
        start = _as_int(cleaned.get("start", 1))
        return (("start", start),) if start is not None and start != 1 else ()
    if node_type == "codeBlock":
        lang = cleaned.get("language")
        return (("language", lang),) if isinstance(lang, str) and lang else ()
    if node_type == "wikiReference":
        return _normalize_wiki_attrs(cleaned)
    if node_type == "sourceBlock":
        md = cleaned.get("markdown")
        return (("markdown", md if isinstance(md, str) else ""),)
    if node_type in ("tableHeader", "tableCell"):
        return _normalize_table_cell_attrs(cleaned)
    return tuple(sorted(cleaned.items()))


def empty_document() -> DocumentNode:
    return DocumentNode(type="doc", content=(DocumentNode(type="paragraph"),))


def validate_document(node: DocumentNode) -> DocumentNode:
    """Ensure a DocumentNode satisfies the shared ProseMirror/Tiptap schema."""
    if node.type != "doc":
        raise ValidationError(f"Document root must be 'doc', got {node.type!r}")
    _validate_node(node)
    return node


def _validate_node(node: DocumentNode) -> None:
    if node.type not in ALLOWED_NODES:
        raise ValidationError(f"Unsupported document node type: {node.type!r}")
    if node.type == "text":
        if node.text is None:
            raise ValidationError("Text node requires text")
        if node.content:
            raise ValidationError("Text node cannot have children")
    for mark in node.marks:
        if mark.type not in ALLOWED_MARKS:
            raise ValidationError(f"Unsupported mark type: {mark.type!r}")
    for child in node.content:
        _validate_node(child)


# ---------------------------------------------------------------------------
# Markdown -> DocumentNode parser
# ---------------------------------------------------------------------------


def _wiki_reference_rule(state: StateInline, silent: bool) -> bool:
    if state.src[state.pos : state.pos + 2] != "[[":
        return False
    match = _WIKI_INLINE.match(state.src[state.pos :])
    if not match:
        return False
    parts = match.group(1).split("|")
    target = parts[0].strip()
    if not target:
        return False
    explicit_label = "|".join(parts[1:]).strip()
    label = explicit_label or _default_wiki_label(target)
    if not silent:
        token = state.push("wiki_reference", "", 0)
        token.content = label
        token.meta = {"target": target, "label": label}
    state.pos += len(match.group(0))
    return True


def _build_parser(*, html: bool = False) -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": html, "breaks": False, "typographer": False}).enable("table")
    md.disable("entity")
    if not html:
        md.inline.ruler.before("link", "wiki_reference", _wiki_reference_rule)
    return md


_RICH_PARSER = _build_parser(html=False)
_SPLIT_PARSER = _build_parser(html=True)


def document_needs_source(markdown: str) -> bool:
    """Mirror frontend `documentNeedsSource`: detect constructs requiring a lossless sourceBlock."""
    prose = _CODE_SPAN_STRIP.sub("", _FENCE_STRIP.sub("", markdown))
    return bool(_NEEDS_SOURCE.search(prose))


def _source_doc(markdown: str) -> DocumentNode:
    return DocumentNode(type="doc", content=(DocumentNode(type="sourceBlock", attrs=(("markdown", markdown),)),))


def _merge_text_nodes(nodes: Sequence[DocumentNode]) -> tuple[DocumentNode, ...]:
    merged: list[DocumentNode] = []
    for node in nodes:
        if node.type == "text":
            if not node.text:
                continue
            if merged and merged[-1].type == "text" and merged[-1].marks == node.marks:
                merged[-1] = replace(merged[-1], text=(merged[-1].text or "") + node.text)
                continue
        merged.append(node)
    return tuple(merged)


def _pop_mark(stack: list[DocumentMark], mark_types: tuple[str, ...]) -> None:
    for i in range(len(stack) - 1, -1, -1):
        if stack[i].type in mark_types:
            stack.pop(i)
            return


def _apply_inline_mark_token(token: Token, stack: list[DocumentMark]) -> bool:
    ttype = token.type
    if ttype == "strong_open":
        stack.append(DocumentMark("bold"))
    elif ttype == "strong_close":
        _pop_mark(stack, ("bold",))
    elif ttype == "em_open":
        stack.append(DocumentMark("italic"))
    elif ttype == "em_close":
        _pop_mark(stack, ("italic",))
    elif ttype == "link_open":
        href = token.attrGet("href")
        if isinstance(href, str) and _ALLOWED_HREF.match(href):
            stack.append(DocumentMark("link", (("href", href),)))
        else:
            stack.append(DocumentMark("_ignored_link"))
    elif ttype == "link_close":
        _pop_mark(stack, ("link", "_ignored_link"))
    else:
        return False
    return True


def _inline_token_node(token: Token, stack: Sequence[DocumentMark]) -> DocumentNode | None:
    ttype = token.type
    if ttype == "hardbreak":
        return DocumentNode(type="hardBreak")
    if ttype == "softbreak":
        return DocumentNode(type="text", text=" ", marks=_normalize_marks(stack))
    if ttype == "code_inline":
        if not token.content:
            return None
        return DocumentNode(type="text", text=token.content, marks=_normalize_marks((*stack, DocumentMark("code"))))
    if ttype == "wiki_reference":
        target = str(token.meta.get("target", ""))
        label = str(token.meta.get("label", _default_wiki_label(target)))
        enclosing = _normalize_marks(m for m in stack if m.type in ("bold", "italic"))
        return DocumentNode(
            type="wikiReference",
            attrs=_wiki_attrs(target),
            content=(DocumentNode(type="text", text=label),),
            marks=enclosing,
        )
    if token.content:
        return DocumentNode(type="text", text=token.content, marks=_normalize_marks(stack))
    return None


def _parse_inlines(tokens: Sequence[Token] | None) -> tuple[DocumentNode, ...]:
    if not tokens:
        return ()
    out: list[DocumentNode] = []
    mark_stack: list[DocumentMark] = []
    for token in tokens:
        if _apply_inline_mark_token(token, mark_stack):
            continue
        node = _inline_token_node(token, mark_stack)
        if node is not None:
            out.append(node)
    return _merge_text_nodes(out)


def _consume_inline_wrapper(
    tokens: Sequence[Token], start: int, end: int, close_type: str
) -> tuple[tuple[DocumentNode, ...], int]:
    inlines: tuple[DocumentNode, ...] = ()
    i = start
    while i < end and tokens[i].type != close_type:
        if tokens[i].type == "inline":
            inlines = _parse_inlines(tokens[i].children)
        i += 1
    return inlines, i + 1


def _consume_one_block(tokens: Sequence[Token], i: int, end: int) -> tuple[DocumentNode | None, int]:
    tok = tokens[i]
    ttype = tok.type
    if ttype == "paragraph_open":
        inlines, nxt = _consume_inline_wrapper(tokens, i + 1, end, "paragraph_close")
        return DocumentNode(type="paragraph", content=inlines), nxt
    if ttype == "heading_open":
        level = int(tok.tag[1]) if len(tok.tag) == 2 and tok.tag[1].isdigit() else 1
        inlines, nxt = _consume_inline_wrapper(tokens, i + 1, end, "heading_close")
        return DocumentNode(type="heading", attrs=(("level", level),), content=inlines), nxt
    if ttype == "blockquote_open":
        children, nxt = _consume_blocks(tokens, i + 1, end, stop_type="blockquote_close")
        return DocumentNode(type="blockquote", content=tuple(children) or (DocumentNode(type="paragraph"),)), nxt
    if ttype == "bullet_list_open":
        items, nxt = _consume_list_items(tokens, i + 1, end, stop_type="bullet_list_close")
        return DocumentNode(type="bulletList", content=tuple(items)), nxt
    if ttype == "ordered_list_open":
        raw_start = tok.attrGet("start")
        start_num = int(raw_start) if isinstance(raw_start, (int, str)) and str(raw_start).isdigit() else 1
        attrs = (("start", start_num),) if start_num != 1 else ()
        items, nxt = _consume_list_items(tokens, i + 1, end, stop_type="ordered_list_close")
        return DocumentNode(type="orderedList", attrs=attrs, content=tuple(items)), nxt
    if ttype in ("fence", "code_block"):
        info = (tok.info or "").strip()
        lang = info.split()[0] if info else ""
        code = tok.content[:-1] if tok.content.endswith("\n") else tok.content
        attrs = (("language", lang),) if lang else ()
        content = (DocumentNode(type="text", text=code),) if code else ()
        return DocumentNode(type="codeBlock", attrs=attrs, content=content), i + 1
    if ttype == "hr":
        return DocumentNode(type="horizontalRule"), i + 1
    if ttype == "table_open":
        rows, nxt = _consume_table_rows(tokens, i + 1, end)
        return (DocumentNode(type="table", content=tuple(rows)) if rows else None), nxt
    return None, i + 1


def _consume_blocks(
    tokens: Sequence[Token], start: int, end: int, *, stop_type: str | None
) -> tuple[list[DocumentNode], int]:
    result: list[DocumentNode] = []
    i = start
    while i < end:
        if stop_type and tokens[i].type == stop_type:
            return result, i + 1
        node, i = _consume_one_block(tokens, i, end)
        if node is not None:
            result.append(node)
    return result, i


def _consume_list_items(
    tokens: Sequence[Token], start: int, end: int, *, stop_type: str
) -> tuple[list[DocumentNode], int]:
    items: list[DocumentNode] = []
    i = start
    while i < end:
        tok = tokens[i]
        if tok.type == stop_type:
            return items, i + 1
        if tok.type == "list_item_open":
            children, i = _consume_blocks(tokens, i + 1, end, stop_type="list_item_close")
            items.append(DocumentNode(type="listItem", content=tuple(children) or (DocumentNode(type="paragraph"),)))
        else:
            i += 1
    return items, i


def _consume_table_row_cells(tokens: Sequence[Token], start: int, end: int) -> tuple[list[DocumentNode], int]:
    cells: list[DocumentNode] = []
    i = start
    while i < end and tokens[i].type != "tr_close":
        if tokens[i].type in ("th_open", "td_open"):
            cell_type = "tableHeader" if tokens[i].type == "th_open" else "tableCell"
            close_type = "th_close" if cell_type == "tableHeader" else "td_close"
            inlines, i = _consume_inline_wrapper(tokens, i + 1, end, close_type)
            cells.append(DocumentNode(type=cell_type, content=(DocumentNode(type="paragraph", content=inlines),)))
        else:
            i += 1
    return cells, i + 1


def _consume_table_rows(tokens: Sequence[Token], start: int, end: int) -> tuple[list[DocumentNode], int]:
    rows: list[DocumentNode] = []
    i = start
    while i < end:
        tok = tokens[i]
        if tok.type == "table_close":
            return rows, i + 1
        if tok.type == "tr_open":
            cells, i = _consume_table_row_cells(tokens, i + 1, end)
            if cells:
                rows.append(DocumentNode(type="tableRow", content=tuple(cells)))
        else:
            i += 1
    return rows, i


def _parse_block_tokens(tokens: Sequence[Token]) -> tuple[DocumentNode, ...]:
    nodes, _ = _consume_blocks(tokens, 0, len(tokens), stop_type=None)
    return tuple(nodes)


def _parse_chunk(chunk: str) -> tuple[DocumentNode, ...]:
    if not chunk.strip():
        return ()
    if document_needs_source(chunk):
        return (DocumentNode(type="sourceBlock", attrs=(("markdown", chunk),)),)
    blocks = _parse_block_tokens(_RICH_PARSER.parse(chunk))
    return blocks or (DocumentNode(type="sourceBlock", attrs=(("markdown", chunk),)),)


def _top_level_line_ranges(text: str) -> list[tuple[int, int]] | None:
    ranges: list[tuple[int, int]] = []
    for tok in _SPLIT_PARSER.parse(text):
        if tok.level == 0 and tok.map is not None and tok.nesting >= 0:
            start_line, end_line = tok.map
            if ranges and start_line < ranges[-1][1]:
                return None
            ranges.append((start_line, end_line))
    return ranges or None


def _split_source_blocks(text: str) -> DocumentNode:
    ranges = _top_level_line_ranges(text)
    if ranges is None:
        return _source_doc(text)
    lines = text.split("\n")
    blocks: list[DocumentNode] = []
    cursor = 0
    for start_line, end_line in ranges:
        if start_line > cursor:
            blocks.extend(_parse_chunk("\n".join(lines[cursor:start_line]).strip("\n")))
        blocks.extend(_parse_chunk("\n".join(lines[start_line:end_line]).strip("\n")))
        cursor = end_line
    if cursor < len(lines):
        blocks.extend(_parse_chunk("\n".join(lines[cursor:]).strip("\n")))
    return DocumentNode(type="doc", content=tuple(blocks) or (DocumentNode(type="paragraph"),))


def document_from_markdown(markdown: str) -> DocumentNode:
    """Parse Markdown into the shared DocumentNode AST, isolating unsupported blocks into sourceBlock."""
    text = normalize_newlines(markdown)
    if not text.strip():
        return empty_document()
    if not document_needs_source(text):
        parsed = _parse_block_tokens(_RICH_PARSER.parse(text))
        return DocumentNode(type="doc", content=parsed or (DocumentNode(type="paragraph"),))
    if _REF_DEFINITION.search(text):
        return _source_doc(text)
    return _split_source_blocks(text)


def markdown_excerpt(markdown: str, limit: int = 140) -> str:
    """Plain text from the first prose paragraph, or the first heading of a heading-only document."""

    def paragraphs(node: DocumentNode) -> Iterable[DocumentNode]:
        if node.type in ("paragraph", "heading"):
            yield node
        else:
            for child in node.content:
                yield from paragraphs(child)

    def label(node: DocumentNode) -> str:
        if node.type == "hardBreak":
            return " "
        return node.text or "".join(label(child) for child in node.content)

    first_heading = ""
    for block in paragraphs(document_from_markdown(markdown)):
        line = " ".join(label(block).split())
        if line:
            excerpt = line if len(line) <= limit else line[: limit - 1].rstrip() + "…"
            if block.type == "paragraph":
                return excerpt
            first_heading = first_heading or excerpt
    return first_heading


# ---------------------------------------------------------------------------
# DocumentNode -> Markdown serializer
# ---------------------------------------------------------------------------


def _escape_prose(text: str) -> str:
    """Escape Markdown syntax chars while keeping intraword underscores unescaped."""
    out: list[str] = []
    n = len(text)
    for idx, ch in enumerate(text):
        if ch in "\\*`[]":
            out.append("\\" + ch)
        elif ch == "_":
            prev_word = idx > 0 and text[idx - 1].isalnum()
            next_word = idx + 1 < n and text[idx + 1].isalnum()
            out.append(ch if (prev_word and next_word) else "\\_")
        else:
            out.append(ch)
    return "".join(out)


def _render_code_span(text: str) -> str:
    runs = re.findall(r"`+", text)
    ticks = "`"
    while ticks in runs:
        ticks += "`"
    pad = " " if text.startswith(("`", " ")) or text.endswith(("`", " ")) else ""
    return f"{ticks}{pad}{text}{pad}{ticks}"


def _wrap_marks(inner: str, marks: Sequence[DocumentMark]) -> str:
    rendered = inner
    ordered = sorted(marks, key=lambda m: {"italic": 0, "bold": 1, "link": 2}.get(m.type, 99))
    for mark in ordered:
        if mark.type == "italic":
            rendered = f"*{rendered}*"
        elif mark.type == "bold":
            rendered = f"**{rendered}**"
        elif mark.type == "link":
            href = mark.attr_dict().get("href", "")
            rendered = f"[{rendered}]({href})"
    return rendered


def _render_wiki_reference(node: DocumentNode, catalog: LinkCatalog | None) -> str:
    target = str(node.attr("target", ""))
    entity_id = node.attr("entityId")
    if catalog is not None and isinstance(entity_id, str) and entity_id:
        resolved_target = catalog.canonical_target(entity_id)
        if resolved_target:
            target = resolved_target
    label = "".join(child.text or "" for child in node.content)
    default_label = _default_wiki_label(target)
    raw = f"[[{target}]]" if not label or label in (target, default_label) else f"[[{target}|{label}]]"
    return _wrap_marks(raw, node.marks)


def _render_inlines(nodes: Sequence[DocumentNode], catalog: LinkCatalog | None = None) -> str:
    parts: list[str] = []
    for node in nodes:
        if node.type == "hardBreak":
            parts.append("  \n")
        elif node.type == "wikiReference":
            parts.append(_render_wiki_reference(node, catalog))
        elif node.type == "text" and node.text:
            has_code = any(m.type == "code" for m in node.marks)
            other_marks = tuple(m for m in node.marks if m.type != "code")
            body = _render_code_span(node.text) if has_code else _escape_prose(node.text)
            parts.append(_wrap_marks(body, other_marks))
    return "".join(parts)


def _render_code_block(node: DocumentNode) -> str:
    lang = node.attr("language", "")
    lang_str = lang if isinstance(lang, str) else ""
    code = "".join(child.text or "" for child in node.content)
    runs = re.findall(r"`+", code)
    fence = "`" * max(3, max((len(r) for r in runs), default=0) + 1)
    return f"{fence}{lang_str}\n{code}\n{fence}" if code else f"{fence}{lang_str}\n\n{fence}"


def _render_list(node: DocumentNode, catalog: LinkCatalog | None) -> str:
    start = node.attr("start", 1)
    start_int = start if isinstance(start, int) and not isinstance(start, bool) else 1
    lines: list[str] = []
    for idx, item in enumerate(node.content):
        prefix = "- " if node.type == "bulletList" else f"{start_int + idx}. "
        lines.append(_render_list_item(item, prefix, " " * len(prefix), catalog))
    return "\n".join(lines)


def _render_block(node: DocumentNode, catalog: LinkCatalog | None = None) -> str:
    ntype = node.type
    if ntype == "paragraph":
        return _render_inlines(node.content, catalog)
    if ntype == "heading":
        level = _as_int(node.attr("level", 1))
        level_int = level if level is not None and 1 <= level <= 6 else 1
        inner = _render_inlines(node.content, catalog)
        return f"{'#' * level_int} {inner}" if inner else "#" * level_int
    if ntype == "horizontalRule":
        return "---"
    if ntype == "sourceBlock":
        md = node.attr("markdown", "")
        return md if isinstance(md, str) else ""
    if ntype == "codeBlock":
        return _render_code_block(node)
    if ntype == "blockquote":
        inner = _render_blocks(node.content, catalog)
        return "\n".join(f"> {line}" if line else ">" for line in inner.split("\n"))
    if ntype in ("bulletList", "orderedList"):
        return _render_list(node, catalog)
    if ntype == "table":
        return _render_table(node, catalog)
    return ""


def _render_list_item(item: DocumentNode, prefix: str, indent: str, catalog: LinkCatalog | None) -> str:
    if not item.content:
        return prefix.rstrip()
    rendered_parts: list[str] = []
    for idx, child in enumerate(item.content):
        block = _render_block(child, catalog)
        if idx == 0:
            block_lines = block.split("\n")
            rendered_parts.append(prefix + block_lines[0])
            for extra in block_lines[1:]:
                rendered_parts.append(indent + extra if extra else "")
        else:
            if child.type not in ("bulletList", "orderedList"):
                rendered_parts.append("")
            for extra in block.split("\n"):
                rendered_parts.append(indent + extra if extra else "")
    return "\n".join(rendered_parts)


def _render_table_cell(cell: DocumentNode, catalog: LinkCatalog | None) -> str:
    parts = [_render_block(child, catalog).replace("\n", "<br>") for child in cell.content]
    return " ".join(p for p in parts if p).replace("|", "\\|")


def _render_table(table: DocumentNode, catalog: LinkCatalog | None) -> str:
    if not table.content:
        return ""
    rows = [[_render_table_cell(cell, catalog) for cell in row.content] for row in table.content]
    width = max((len(r) for r in rows), default=0)
    if width == 0:
        return ""
    padded = [r + [""] * (width - len(r)) for r in rows]
    lines = ["| " + " | ".join(padded[0]) + " |", "| " + " | ".join("---" for _ in range(width)) + " |"]
    for row in padded[1:]:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def _render_blocks(blocks: Sequence[DocumentNode], catalog: LinkCatalog | None = None) -> str:
    if not blocks:
        return ""
    if len(blocks) == 1 and blocks[0].type == "paragraph" and not blocks[0].content:
        return ""
    return "\n\n".join(_render_block(block, catalog) for block in blocks)


def document_markdown(doc: DocumentNode, *, catalog: LinkCatalog | None = None) -> str:
    """Project a DocumentNode AST back into canonical Markdown, disambiguating paths when catalog is given."""
    if doc.type != "doc":
        raise ValidationError(f"Expected doc node, got {doc.type!r}")
    return _render_blocks(doc.content, catalog)


# ---------------------------------------------------------------------------
# AST link transforms: bind entityIds, rename, and remap IDs across forks
# ---------------------------------------------------------------------------


def bind_document_links(
    node: DocumentNode,
    catalog: LinkCatalog,
    *,
    current_folder: tuple[str, ...] = (),
    only_entity_ids: Collection[str] | None = None,
) -> DocumentNode:
    """Bind unresolved wikiReference nodes to entityIds and refresh disambiguated targets."""
    if node.type == "wikiReference":
        return _bind_wiki_node(node, catalog, current_folder, only_entity_ids)
    if not node.content:
        return node
    new_children = tuple(
        bind_document_links(child, catalog, current_folder=current_folder, only_entity_ids=only_entity_ids)
        for child in node.content
    )
    return node if new_children == node.content else replace(node, content=new_children)


def _bind_wiki_node(
    node: DocumentNode,
    catalog: LinkCatalog,
    current_folder: tuple[str, ...],
    only_entity_ids: Collection[str] | None = None,
) -> DocumentNode:
    target = str(node.attr("target", ""))
    entity_id = node.attr("entityId")
    if isinstance(entity_id, str) and entity_id:
        if only_entity_ids is not None and entity_id not in only_entity_ids:
            return node
        canonical = catalog.canonical_target(entity_id)
        if canonical is None:
            return node
        new_attrs = _wiki_attrs(canonical, entity_id)
        return node if new_attrs == node.attrs else replace(node, attrs=new_attrs)
    matched = catalog.resolve(target, current_folder=current_folder)
    if matched is None:
        return node
    if only_entity_ids is not None and matched.entity_id not in only_entity_ids:
        return node
    canonical = catalog.canonical_target(matched.entity_id) or matched.name
    return replace(node, attrs=_wiki_attrs(canonical, matched.entity_id))


def rename_document_links(
    node: DocumentNode,
    previous: str,
    name: str,
    *,
    entity_id: str | None = None,
    new_target: str | None = None,
    previous_path: str | None = None,
    unique_previous: bool = True,
) -> DocumentNode:
    """Rename matching wikiReference nodes, scoping strictly by entityId when bound."""
    old_norm = normalize_name(previous)
    old_path_norm = _normalize_path(previous_path) if previous_path else None
    target_value = new_target or name
    return _rename_node(node, old_norm, old_path_norm, name, target_value, entity_id, unique_previous)


def _matches_unbound_target(target: str, old_norm: str, old_path_norm: str | None, unique_previous: bool) -> bool:
    if old_path_norm and _normalize_path(target) == old_path_norm:
        return True
    if "/" not in target and unique_previous and normalize_name(target) == old_norm:
        return True
    return False


def _rename_wiki_node(
    node: DocumentNode,
    old_norm: str,
    old_path_norm: str | None,
    new_name: str,
    target_value: str,
    entity_id: str | None,
    unique_previous: bool,
) -> DocumentNode:
    target = str(node.attr("target", ""))
    bound_id = node.attr("entityId")
    bound_str = bound_id if isinstance(bound_id, str) and bound_id else None

    if bound_str is not None:
        if entity_id is None or bound_str != entity_id:
            return node
    elif not _matches_unbound_target(target, old_norm, old_path_norm, unique_previous):
        return node

    label = "".join(child.text or "" for child in node.content)
    default_old = _default_wiki_label(target)
    keep_custom_label = bool(label) and normalize_name(label) not in (old_norm, normalize_name(default_old))
    new_content = node.content if keep_custom_label else (DocumentNode(type="text", text=new_name),)
    new_attrs = _wiki_attrs(target_value, bound_str or entity_id)
    if new_attrs == node.attrs and new_content == node.content:
        return node
    return replace(node, attrs=new_attrs, content=new_content)


def _rename_node(
    node: DocumentNode,
    old_norm: str,
    old_path_norm: str | None,
    new_name: str,
    target_value: str,
    entity_id: str | None,
    unique_previous: bool,
) -> DocumentNode:
    if node.type == "wikiReference":
        return _rename_wiki_node(node, old_norm, old_path_norm, new_name, target_value, entity_id, unique_previous)
    if not node.content:
        return node
    new_children = tuple(
        _rename_node(child, old_norm, old_path_norm, new_name, target_value, entity_id, unique_previous)
        for child in node.content
    )
    return node if new_children == node.content else replace(node, content=new_children)


def remap_document_entity_ids(node: DocumentNode, mapping: Mapping[str, str]) -> DocumentNode:
    """Remap bound wikiReference entityIds when copying or forking a container."""
    if not mapping:
        return node
    if node.type == "wikiReference":
        bound_id = node.attr("entityId")
        if isinstance(bound_id, str) and bound_id in mapping:
            target = str(node.attr("target", ""))
            return replace(node, attrs=_wiki_attrs(target, mapping[bound_id]))
        return node
    if not node.content:
        return node
    new_children = tuple(remap_document_entity_ids(child, mapping) for child in node.content)
    return node if new_children == node.content else replace(node, content=new_children)


__all__ = [
    "ALLOWED_MARKS",
    "ALLOWED_NODES",
    "DocumentLinkTarget",
    "DocumentMark",
    "DocumentNode",
    "LinkCatalog",
    "bind_document_links",
    "document_from_markdown",
    "document_markdown",
    "document_needs_source",
    "empty_document",
    "markdown_excerpt",
    "remap_document_entity_ids",
    "rename_document_links",
    "validate_document",
]
