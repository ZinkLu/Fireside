"""Module content fingerprints and readiness checks."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence

from pydantic import TypeAdapter

from fireside.models.module import ModuleContent
from fireside.models.world import DocumentDirectoryEntry

_CONTENT = TypeAdapter(ModuleContent)


def content_fingerprint(content: ModuleContent) -> str:
    data = _CONTENT.dump_python(content, mode="json")
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def seated_count(entities: Sequence[DocumentDirectoryEntry]) -> int:
    """Characters of a container that hold a seat."""
    return sum(1 for entity in entities if entity.seat is not None)


def module_missing(entities: Sequence[DocumentDirectoryEntry]) -> tuple[str, ...]:
    missing: list[str] = []
    characters = [entity for entity in entities if entity.doc_type == "character"]
    if not characters:
        missing.append("Create a character")
    elif not any(entity.seat is not None for entity in characters):
        missing.append("Seat a character")
    return tuple(missing)
