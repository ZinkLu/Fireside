"""Module content fingerprints and readiness checks."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence

from pydantic import TypeAdapter

from fireside.models.module import Module, ModuleContent
from fireside.models.world import DocumentDirectoryEntry

_CONTENT = TypeAdapter(ModuleContent)


def content_fingerprint(content: ModuleContent) -> str:
    data = _CONTENT.dump_python(content, mode="json")
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def module_missing(module: Module, entities: Sequence[DocumentDirectoryEntry]) -> tuple[str, ...]:
    missing: list[str] = []
    active = {entity.id for entity in entities if entity.doc_type == "character"}
    if not active:
        missing.append("Create a character")
    elif not any(member.entity_id in active for member in module.cast):
        missing.append("Choose a character for the cast")
    return tuple(missing)
