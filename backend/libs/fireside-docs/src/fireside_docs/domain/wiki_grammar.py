"""Named Markdown wiki links, excluding escaped text and code spans."""

from __future__ import annotations

import re
from collections.abc import Iterator

from fireside_kernel.text import normalize_name
from pydantic import JsonValue

_LINK = re.compile(r"\\.|(?P<ticks>`+).*?(?P=ticks)|\[\[([^\[\]|\n]+)(\|[^\[\]\n]*)?\]\]", re.DOTALL)


def link_target(reference: str) -> str:
    match = _LINK.fullmatch(reference.strip())
    return match[2].strip() if match and match[2] else reference


def targets(text: str) -> Iterator[str]:
    for match in _LINK.finditer(text):
        if match[2]:
            yield match[2].strip()


def rename_links(text: str, previous: str, name: str) -> str:
    old = normalize_name(previous)
    return _LINK.sub(
        lambda m: "[[" + name + (m[3] or "") + "]]" if m[2] and normalize_name(m[2]) == old else m[0], text
    )


def rename_attribute_links(value: JsonValue, previous: str, name: str) -> JsonValue:
    if isinstance(value, str):
        return rename_links(value, previous, name)
    if isinstance(value, list):
        return [rename_attribute_links(item, previous, name) for item in value]
    if isinstance(value, dict):
        return {k: rename_attribute_links(item, previous, name) for k, item in value.items()}
    return value


def attribute_targets(value: JsonValue) -> Iterator[str]:
    if isinstance(value, str):
        yield from targets(value)
    elif isinstance(value, list):
        for item in value:
            yield from attribute_targets(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from attribute_targets(item)


__all__ = ["attribute_targets", "link_target", "rename_attribute_links", "rename_links", "targets"]
