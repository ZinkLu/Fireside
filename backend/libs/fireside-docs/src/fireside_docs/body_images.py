"""Standalone document body image syntax, lossless rewriting, and play-model projection."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

ASSET_PREFIX = "asset:"
ARCHIVE_PREFIX = "assets/"
_ASSET_ID_PATTERN = r"med_[A-Za-z0-9_-]+"
_ARCHIVE_NAME_PATTERN = r"(?!.*\.\.)[A-Za-z0-9][A-Za-z0-9._-]*"

_FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_ATX_HEADING_RE = re.compile(r"^ {0,3}#{1,6}(?:[ \t]|$)")
_THEMATIC_BREAK_RE = re.compile(r"^ {0,3}(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$")
_BLOCKQUOTE_RE = re.compile(r"^ {0,3}>")
_LIST_INTERRUPT_RE = re.compile(r"^ {0,3}(?:[-*+][ \t]+\S|1[.)][ \t]+\S)")


def _block_pattern(prefix: str, target_pattern: str = _ASSET_ID_PATTERN) -> re.Pattern[str]:
    return re.compile(
        rf"^(?P<lead> {{0,3}})!\[(?P<alt>[^\]\r\n]*)\]"
        rf"\({re.escape(prefix)}(?P<id>{target_pattern})\)(?P<trail>[ \t]*)$"
    )


_ASSET_BLOCK_RE = _block_pattern(ASSET_PREFIX, _ASSET_ID_PATTERN)
_ARCHIVE_BLOCK_RE = _block_pattern(ARCHIVE_PREFIX, _ARCHIVE_NAME_PATTERN)


def _pattern_for(prefix: str) -> re.Pattern[str]:
    if prefix == ASSET_PREFIX:
        return _ASSET_BLOCK_RE
    if prefix == ARCHIVE_PREFIX:
        return _ARCHIVE_BLOCK_RE
    return _block_pattern(prefix)


@dataclass(frozen=True, slots=True)
class BodyImage:
    """A standalone-paragraph document image pointing at a media asset."""

    alt: str
    asset_id: str


def parse_body_image_block(markdown: str, *, prefix: str = ASSET_PREFIX) -> BodyImage | None:
    """Parse a single standalone image block (`![alt](asset:<asset_id>)`), or return None."""
    if "\n" in markdown or "\r" in markdown:
        return None
    match = _pattern_for(prefix).match(markdown)
    if match is None:
        return None
    return BodyImage(alt=match.group("alt"), asset_id=match.group("id"))


def format_body_image_block(alt: str, asset_id: str, *, prefix: str = ASSET_PREFIX) -> str:
    """Format a standalone body image block whose alt text safely round-trips."""
    safe_alt = re.sub(r"[\r\n]+", " ", alt).replace("]", "")
    return f"![{safe_alt}]({prefix}{asset_id})"


def _fence_open(line: str) -> tuple[str, int] | None:
    match = _FENCE_OPEN_RE.match(line)
    if match is None:
        return None
    marker, info = match.group(1), match.group(2)
    if marker[0] == "`" and "`" in info:
        return None
    return marker[0], len(marker)


def _fence_close(line: str, char: str, length: int) -> bool:
    stripped = line.rstrip(" \t")
    leading = len(stripped) - len(stripped.lstrip(" "))
    if leading > 3:
        return False
    core = stripped[leading:]
    return len(core) >= length and all(ch == char for ch in core)


def _prev_allows_standalone(lines: Sequence[str], index: int, closed_fences: set[int]) -> bool:
    if index == 0:
        return True
    prev = lines[index - 1]
    if not prev.strip():
        return True
    return (
        (index - 1) in closed_fences
        or _ATX_HEADING_RE.match(prev) is not None
        or _THEMATIC_BREAK_RE.match(prev) is not None
    )


def _next_allows_standalone(lines: Sequence[str], index: int) -> bool:
    if index + 1 >= len(lines):
        return True
    nxt = lines[index + 1]
    if not nxt.strip():
        return True
    return (
        _ATX_HEADING_RE.match(nxt) is not None
        or _fence_open(nxt) is not None
        or _BLOCKQUOTE_RE.match(nxt) is not None
        or _LIST_INTERRUPT_RE.match(nxt) is not None
    )


def _standalone_matches(lines: Sequence[str], *, prefix: str) -> dict[int, re.Match[str]]:
    pattern = _pattern_for(prefix)
    fence: tuple[str, int] | None = None
    closed_fences: set[int] = set()
    matches: dict[int, re.Match[str]] = {}
    for idx, line in enumerate(lines):
        if fence is not None:
            if _fence_close(line, fence[0], fence[1]):
                fence = None
                closed_fences.add(idx)
            continue
        opened = _fence_open(line)
        if opened is not None:
            fence = opened
            continue
        match = pattern.match(line)
        if match is None:
            continue
        if _prev_allows_standalone(lines, idx, closed_fences) and _next_allows_standalone(lines, idx):
            matches[idx] = match
    return matches


def extract_body_images(markdown: str, *, prefix: str = ASSET_PREFIX) -> tuple[BodyImage, ...]:
    """Return every standalone-paragraph body image in document order, skipping fenced code blocks."""
    if not markdown or prefix not in markdown:
        return ()
    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    found = _standalone_matches(lines, prefix=prefix)
    return tuple(BodyImage(alt=m.group("alt"), asset_id=m.group("id")) for _, m in sorted(found.items()))


def extract_body_asset_ids(markdown: str) -> set[str]:
    """Return distinct media asset IDs referenced by standalone `![alt](asset:<id>)` blocks."""
    return {img.asset_id for img in extract_body_images(markdown, prefix=ASSET_PREFIX)}


def extract_body_archive_paths(markdown: str) -> set[str]:
    """Return distinct `assets/<id>` archive paths referenced by standalone image blocks."""
    return {f"{ARCHIVE_PREFIX}{img.asset_id}" for img in extract_body_images(markdown, prefix=ARCHIVE_PREFIX)}


def rewrite_body_asset_refs(
    markdown: str,
    mapping: Mapping[str, str],
    *,
    from_prefix: str = ASSET_PREFIX,
    to_prefix: str = ASSET_PREFIX,
    match_with_prefix: bool = False,
) -> str:
    """Losslessly rewrite standalone body image targets according to `mapping`."""
    if not markdown or not mapping or from_prefix not in markdown:
        return markdown
    raw_lines = markdown.splitlines(keepends=True)
    plain_lines = [line.rstrip("\r\n") for line in raw_lines]
    found = _standalone_matches(plain_lines, prefix=from_prefix)
    if not found:
        return markdown
    changed = False
    for idx, match in found.items():
        asset_id = match.group("id")
        lookup = f"{from_prefix}{asset_id}" if match_with_prefix else asset_id
        replacement = mapping.get(lookup)
        if replacement is None:
            continue
        ending = raw_lines[idx][len(plain_lines[idx]) :]
        raw_lines[idx] = (
            f"{match.group('lead')}![{match.group('alt')}]({to_prefix}{replacement}){match.group('trail')}{ending}"
        )
        changed = True
    return "".join(raw_lines) if changed else markdown


def _is_escaped(text: str, index: int) -> bool:
    slashes = 0
    pos = index - 1
    while pos >= 0 and text[pos] == "\\":
        slashes += 1
        pos -= 1
    return slashes % 2 == 1


def _scan_brackets(line: str, start: int) -> int | None:
    """Return index of matching `]` for `[` at `start`, or None."""
    i, n, depth = start + 1, len(line), 1
    while i < n:
        ch = line[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        depth += 1 if ch == "[" else -1 if ch == "]" else 0
        if depth == 0:
            return i
        i += 1
    return None


def _scan_balanced_parens(line: str, start: int) -> int | None:
    """Return index right after the closing `)` matching an open paren before `start`."""
    i, n, depth = start, len(line), 1
    while i < n and depth > 0:
        ch = line[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        depth += 1 if ch == "(" else -1 if ch == ")" else 0
        i += 1
    return i if depth == 0 else None


def _scan_angle_dest(line: str, start: int) -> int | None:
    """Return index right after `>` starting from `<` at `start`, or None."""
    i, n = start + 1, len(line)
    while i < n:
        if line[i] == "\\" and i + 1 < n:
            i += 2
            continue
        if line[i] == ">":
            return i + 1
        i += 1
    return None


def _scan_image_end(line: str, start: int) -> tuple[str, int] | None:
    """Parse `![alt](dest)` starting at `start` (pointing at `!`), returning `(alt, end_index)`."""
    if start + 1 >= len(line) or line[start] != "!" or line[start + 1] != "[":
        return None
    close_bracket = _scan_brackets(line, start + 1)
    if close_bracket is None or close_bracket + 1 >= len(line) or line[close_bracket + 1] != "(":
        return None
    alt = line[start + 2 : close_bracket]
    j = close_bracket + 2
    while j < len(line) and line[j] in " \t":
        j += 1
    if j < len(line) and line[j] == "<":
        after_angle = _scan_angle_dest(line, j)
        if after_angle is None:
            return None
        j = after_angle
    end = _scan_balanced_parens(line, j)
    return (alt, end) if end is not None else None


def _project_line_images(line: str) -> str:
    if "![" not in line:
        return line
    out: list[str] = []
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == "`" and not _is_escaped(line, i):
            tick_end = i
            while tick_end < n and line[tick_end] == "`":
                tick_end += 1
            ticks = line[i:tick_end]
            close = line.find(ticks, tick_end)
            if close >= 0:
                end = close + len(ticks)
                out.append(line[i:end])
                i = end
                continue
            out.append(ticks)
            i = tick_end
            continue
        if ch == "!" and not _is_escaped(line, i):
            parsed = _scan_image_end(line, i)
            if parsed is not None:
                alt, end = parsed
                label = alt.strip()
                out.append(f"[image: {label}]" if label else "[image]")
                i = end
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def project_images_for_play(markdown: str) -> str:
    """Replace Markdown images `![alt](...)` with `[image: alt]` or `[image]` for play models."""
    if not markdown or "![" not in markdown:
        return markdown
    raw_lines = markdown.splitlines(keepends=True)
    fence: tuple[str, int] | None = None
    out: list[str] = []
    for raw in raw_lines:
        plain = raw.rstrip("\r\n")
        ending = raw[len(plain) :]
        if fence is not None:
            if _fence_close(plain, fence[0], fence[1]):
                fence = None
            out.append(raw)
            continue
        opened = _fence_open(plain)
        if opened is not None:
            fence = opened
            out.append(raw)
            continue
        out.append(_project_line_images(plain) + ending)
    return "".join(out)


__all__ = [
    "ARCHIVE_PREFIX",
    "ASSET_PREFIX",
    "BodyImage",
    "extract_body_archive_paths",
    "extract_body_asset_ids",
    "extract_body_images",
    "format_body_image_block",
    "parse_body_image_block",
    "project_images_for_play",
    "rewrite_body_asset_refs",
]
