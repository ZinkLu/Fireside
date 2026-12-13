"""Rules, rule snapshots and document type schemas, with the identifiers and fingerprints they persist."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from typing import Literal

from fireside_docs.wiki_grammar import link_target
from fireside_kernel.errors import ValidationError
from fireside_kernel.text import normalize_name
from pydantic import JsonValue, TypeAdapter
from pydantic import ValidationError as InputError

from fireside_models.base import FrozenModel
from fireside_models.ids import RuleSnapshotId, WorldId
from fireside_models.world import Entity, TreeNode, document_paths

RULE_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")


def check_rule_id(system: str) -> str:
    if not RULE_ID.fullmatch(system):
        raise ValidationError("Invalid rule identifier", {"system": system})
    return system


class Rule(FrozenModel):
    system: str
    title: str
    world_id: WorldId
    doc_types: tuple[DocumentTypeSchema, ...]
    active_snapshot_id: RuleSnapshotId | None = None


class RuleDocument(Entity):
    path: str

    @classmethod
    def of(cls, entity: Entity, path: str) -> RuleDocument:
        return cls(
            id=entity.id,
            container_id=entity.container_id,
            name=entity.name,
            doc_type=entity.doc_type,
            summary=entity.summary,
            avatar_ref=entity.avatar_ref,
            attributes=entity.attributes,
            aliases=entity.aliases,
            body_markdown=entity.body_markdown,
            meta=entity.meta,
            path=path,
        )

    @property
    def core(self) -> bool:
        return self.doc_type != "table_ui" and self.attributes.get("core") is True


class RuleSnapshot(FrozenModel):
    id: RuleSnapshotId
    system: str
    title: str
    fingerprint: str
    doc_types: tuple[DocumentTypeSchema, ...]
    file_tree: tuple[TreeNode, ...]
    documents: tuple[RuleDocument, ...]

    @property
    def play_documents(self) -> tuple[RuleDocument, ...]:
        return tuple(doc for doc in self.documents if doc.doc_type != "table_ui")

    @property
    def core_markdown(self) -> str:
        return "\n\n".join(f"# {doc.name}\n\n{doc.body_markdown}" for doc in self.play_documents if doc.core)

    def document(self, reference: str) -> RuleDocument | None:
        for doc in self.play_documents:
            if doc.path == reference:
                return doc
        target = normalize_name(link_target(reference))
        matches = [d for d in self.play_documents if any(normalize_name(n) == target for n in (d.name, *d.aliases))]
        return matches[0] if len(matches) == 1 else None


def rule_fingerprint(
    system: str,
    title: str,
    doc_types: tuple[DocumentTypeSchema, ...],
    tree: tuple[TreeNode, ...],
    documents: tuple[RuleDocument, ...],
) -> str:
    by_id: dict[str, str] = {d.id: d.path for d in documents}
    directories = document_paths(tree, kind="folder")
    layout = [(n.kind, "/".join(directories[n.id]) if n.kind == "folder" else by_id[n.id]) for n in tree]
    logical_docs = [
        {k: v for k, v in d.model_dump().items() if k not in {"id", "container_id", "source"}} for d in documents
    ]
    payload = {
        "system": system,
        "title": title,
        "doc_types": [dt.model_dump() for dt in doc_types],
        "file_tree": layout,
        "documents": logical_docs,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


PropertyKind = Literal["text", "number", "boolean", "select", "list", "object"]


class PropertySchema(FrozenModel):
    key: str
    hint: str = ""
    kind: PropertyKind = "text"
    default: str = ""
    options: tuple[str, ...] = ()
    group: str = ""
    aliases: tuple[str, ...] = ()

    def accepts(self, value: JsonValue) -> bool:
        return (
            (self.kind in {"text", "select"} and isinstance(value, str))
            or (self.kind == "number" and type(value) in (int, float))
            or (self.kind == "boolean" and isinstance(value, bool))
            or (self.kind == "list" and isinstance(value, list))
            or (self.kind == "object" and isinstance(value, dict))
        )

    def default_value(self) -> JsonValue:
        """Convert the editable default to the attribute's JSON type."""
        if self.kind in {"select", "text"}:
            return self.default
        try:
            value = _JSON_VALUE.validate_json(self.default)
        except InputError:
            value = None
        if self.accepts(value):
            return value
        raise ValidationError("Invalid property default", {"property": self.key, "kind": self.kind})


_JSON_VALUE = TypeAdapter(JsonValue)


class DocumentTypeSchema(FrozenModel):
    key: str
    label: str
    icon: str = "file"
    description: str = ""
    from_rule: bool = False
    default_folder: str = ""
    aliases: tuple[str, ...] = ()
    properties: tuple[PropertySchema, ...] = ()
    body_template: str = ""


class RuleDocumentSchema(FrozenModel):
    system: str
    title: str
    doc_types: tuple[DocumentTypeSchema, ...]

    def doc_type(self, key: str) -> DocumentTypeSchema | None:
        clean = normalize_name(key)
        for item in self.doc_types:
            if normalize_name(item.key) == clean:
                return item
        return None

    def find_by_alias(self, name: str) -> DocumentTypeSchema | None:
        clean = normalize_name(name)
        if not clean:
            return None
        for item in self.doc_types:
            names = (item.key, item.label, item.default_folder, *item.aliases)
            if any(normalize_name(candidate) == clean for candidate in names if candidate):
                return item
        return None


TABLE_UI_TYPE = DocumentTypeSchema(
    key="table_ui", label="Table UI", body_template='<character_card version="1"><remaining_fields /></character_card>'
)

BASE_DOC_TYPES = (
    DocumentTypeSchema(key="text", label="Text"),
    DocumentTypeSchema(key="character", label="Character", icon="user"),
    DocumentTypeSchema(key="item", label="Item", icon="box"),
)


def resolve_rule_schema(
    system: str, *, title: str = "", extra_doc_types: Sequence[DocumentTypeSchema] = ()
) -> RuleDocumentSchema:
    text, character, item = BASE_DOC_TYPES
    types = {character.key: character}
    if not system:
        types[item.key] = item
    for definition in extra_doc_types:
        if definition.key not in {"text", "table_ui"}:
            types[definition.key] = definition.model_copy(update={"from_rule": True})
    return RuleDocumentSchema(
        system=system, title=title or system or "World", doc_types=(text, *types.values(), TABLE_UI_TYPE)
    )


def base_world_schema() -> RuleDocumentSchema:
    return resolve_rule_schema("")
