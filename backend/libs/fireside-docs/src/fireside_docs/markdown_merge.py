"""Block-level Markdown chunking and three-way sequence merge fallback (Loro-free)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from difflib import SequenceMatcher
from typing import Literal

_FENCE_OPEN_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})(.*)$")
_LIST_ITEM_RE = re.compile(r"^([ \t]*)([-+*]|\d{1,9}[.)])([ \t]+|$)")


def _sequence_hunks(base_seq: Sequence[str], target_seq: Sequence[str]) -> list[tuple[int, int, tuple[str, ...]]]:
    hunks: list[tuple[int, int, tuple[str, ...]]] = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, base_seq, target_seq, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        if tag == "replace" and (i2 - i1) > 1 and (j2 - j1) > 1:
            paired = min(i2 - i1, j2 - j1)
            for k in range(paired - 1):
                hunks.append((i1 + k, i1 + k + 1, (target_seq[j1 + k],)))
            hunks.append((i1 + paired - 1, i2, tuple(target_seq[j1 + paired - 1 : j2])))
        else:
            hunks.append((i1, i2, tuple(target_seq[j1:j2])))
    return hunks


def _hunks_overlap(a: tuple[int, int, tuple[str, ...]], b: tuple[int, int, tuple[str, ...]]) -> bool:
    a1, a2, _ = a
    b1, b2, _ = b
    if a1 == a2 and b1 == b2:
        return False
    if a1 == a2:
        return b1 <= a1 < b2
    if b1 == b2:
        return a1 <= b1 < a2
    return max(a1, b1) < min(a2, b2)


def merge_three_way_hunks(
    base_seq: Sequence[str],
    ours_seq: Sequence[str],
    live_seq: Sequence[str],
    *,
    ai_touched_items: set[str] | None = None,
) -> list[tuple[str, Literal["merged", "ours", "live"]]]:
    """Three-way merge of ordered sequences where `ours` wins overlapping hunks and non-overlapping `live` wins."""
    ours_hunks = _sequence_hunks(base_seq, ours_seq)
    live_hunks = _sequence_hunks(base_seq, live_seq)
    touched = ai_touched_items or set()

    # Classify each hunk as overlapping (with at least one deletion conflict) or disjoint.
    ours_overlaps = [any(_hunks_overlap(oh, lh) for lh in live_hunks) for oh in ours_hunks]
    live_overlaps = [any(_hunks_overlap(oh, lh) for oh in ours_hunks) for lh in live_hunks]

    # Build non-overlapping actions keyed by start index in base_seq.
    events: list[tuple[int, int, Literal["ours", "live"], tuple[str, ...]]] = []
    for oh, is_ov in zip(ours_hunks, ours_overlaps, strict=True):
        _ = is_ov
        events.append((oh[0], oh[1], "ours", oh[2]))
    for lh, is_ov in zip(live_hunks, live_overlaps, strict=True):
        if is_ov:
            continue
        li1, li2, l_ins = lh
        # Edit-vs-delete: if live deleted any base item modified by AI, prefer ours for those items.
        ai_edited_deleted = tuple(b_id for b_id in base_seq[li1:li2] if b_id in touched)
        if ai_edited_deleted:
            events.append((li1, li2, "ours", ai_edited_deleted))
        else:
            events.append((li1, li2, "live", l_ins))

    events.sort(key=lambda e: (e[0], e[1], 0 if e[2] == "live" else 1))
    result: list[tuple[str, Literal["merged", "ours", "live"]]] = []
    pos = 0
    for start, end, source, inserted in events:
        if start < pos:
            continue
        while pos < start:
            result.append((base_seq[pos], "merged"))
            pos += 1
        for item in inserted:
            result.append((item, source))
        pos = max(pos, end)
    while pos < len(base_seq):
        result.append((base_seq[pos], "merged"))
        pos += 1
    return result


def _leading_columns(line: str) -> int:
    cols = 0
    for ch in line:
        if ch == " ":
            cols += 1
        elif ch == "\t":
            cols += 4 - (cols % 4)
        else:
            break
    return cols


def _match_fence_open(line: str, *, max_indent: int | None) -> tuple[str, int] | None:
    if max_indent is not None and _leading_columns(line) > max_indent:
        return None
    match = _FENCE_OPEN_RE.match(line)
    if match is None:
        return None
    fence, info = match.group(1), match.group(2)
    if fence[0] == "`" and "`" in info:
        return None
    return fence[0], len(fence)


def _is_fence_close(line: str, char: str, length: int, *, max_indent: int | None) -> bool:
    if max_indent is not None and _leading_columns(line) > max_indent:
        return False
    stripped = line.strip(" \t")
    return len(stripped) >= length and set(stripped) == {char}


def _list_content_indent(line: str) -> int | None:
    match = _LIST_ITEM_RE.match(line)
    if match is None:
        return None
    indent_str, marker, space = match.group(1), match.group(2), match.group(3)
    leading = _leading_columns(indent_str)
    if leading > 3:
        return None
    after_marker = leading + len(marker)
    cols = after_marker
    for ch in space:
        if ch == " ":
            cols += 1
        elif ch == "\t":
            cols += 4 - (cols % 4)
    space_cols = cols - after_marker
    # CommonMark caps blank/over-indented list marker spacing to one column.
    if space_cols == 0 or space_cols >= 5:
        space_cols = 1
    return after_marker + space_cols


def _next_non_blank_indices(lines: Sequence[str]) -> list[int]:
    n = len(lines)
    indices = [n] * n
    upcoming = n
    for idx in range(n - 1, -1, -1):
        if lines[idx].strip():
            upcoming = idx
        indices[idx] = upcoming
    return indices


def _advance_list_indent(line: str, *, has_current: bool, list_indent: int | None) -> int | None:
    if not has_current:
        return _list_content_indent(line)
    if list_indent is not None and _leading_columns(line) < list_indent:
        updated = _list_content_indent(line)
        if updated is not None:
            return updated
    return list_indent


def split_markdown_blocks(markdown: str) -> list[str]:
    """Split Markdown on block-separating blank lines without tearing fenced code blocks or list continuations.

    Boundaries:
    - Backtick (```+) and tilde (~~~+) fenced code blocks stay atomic across any internal blank lines,
      including fences indented inside list items.
    - Indented list-item continuations (multi-paragraph list items, nested lists, or indented code blocks
      whose leading indentation meets the item's CommonMark content column) remain attached to their item.
    - Sibling top-level loose list items separated by blank lines still split into separate blocks so
      concurrent edits to distinct loose items merge independently.
    - Top-level 4-space indented code blocks (not emitted by canonical Fireside Markdown) still split on
      blank lines.
    """
    if not markdown:
        return []
    lines = markdown.split("\n")
    n = len(lines)
    next_non_blank = _next_non_blank_indices(lines)

    blocks: list[str] = []
    current: list[str] = []
    fence: tuple[str, int] | None = None
    list_indent: int | None = None

    for idx, line in enumerate(lines):
        max_indent = None if list_indent is not None else 3
        if fence is not None:
            current.append(line)
            if _is_fence_close(line, fence[0], fence[1], max_indent=max_indent):
                fence = None
            continue

        if current and line == "" and idx < n - 1:
            nxt = next_non_blank[idx]
            if list_indent is not None and nxt < n and _leading_columns(lines[nxt]) >= list_indent:
                current.append(line)
                continue
            blocks.append("\n".join(current))
            current = []
            list_indent = None
            continue

        list_indent = _advance_list_indent(line, has_current=bool(current), list_indent=list_indent)
        fence = _match_fence_open(line, max_indent=None if list_indent is not None else 3)
        current.append(line)

    if current:
        blocks.append("\n".join(current))
    return blocks


def three_way_merge_markdown_ours(base_markdown: str, ours_markdown: str, theirs_markdown: str) -> str:
    """Block-level 3-way fallback for proposals without Loro deltas: ours wins overlaps, theirs wins elsewhere."""
    base_blocks = split_markdown_blocks(base_markdown)
    ours_blocks = split_markdown_blocks(ours_markdown)
    theirs_blocks = split_markdown_blocks(theirs_markdown)
    chosen = merge_three_way_hunks(base_blocks, ours_blocks, theirs_blocks)
    return "\n\n".join(text for text, _ in chosen)


__all__ = [
    "merge_three_way_hunks",
    "split_markdown_blocks",
    "three_way_merge_markdown_ours",
]
