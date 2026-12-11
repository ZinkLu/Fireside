"""Module content fingerprints and readiness checks."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence

from fireside_kernel.text import normalize_name
from pydantic import TypeAdapter

from fireside_models.ids import EntityId, WorldId
from fireside_models.module import ModuleContent
from fireside_models.world import DocumentDirectoryEntry, Entity, TreeNode

_CONTENT = TypeAdapter(ModuleContent)


def legacy_front_page(
    content: ModuleContent, world_id: WorldId, page_id: EntityId, *, catalog_description: str = ""
) -> ModuleContent:
    """Lift only the previously public lobby text and cover into a new, independently editable document."""
    names = {normalize_name(name) for doc in content.entities for name in (doc.name, *doc.aliases)}
    name = "Title Page"
    index = 1
    while normalize_name(name) in names:
        index += 1
        name = f"Title Page {index}"
    body = content.seed
    if catalog_description and catalog_description.strip() != body.strip():
        body = "\n\n".join(filter(None, (catalog_description, body)))
    page = Entity(id=page_id, container_id=world_id, name=name, body_markdown=body, avatar_ref=content.cover_ref)
    listed = {node.id for node in content.file_tree}
    missing = (
        TreeNode(id=doc.id, kind="file")
        for doc in sorted(content.entities, key=lambda d: d.name)
        if doc.id not in listed
    )
    return content.model_copy(
        update={
            "front_page_id": page.id,
            "entities": tuple(sorted((*content.entities, page), key=lambda doc: doc.name)),
            "file_tree": (TreeNode(id=page.id, kind="file"), *content.file_tree, *missing),
        }
    )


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
