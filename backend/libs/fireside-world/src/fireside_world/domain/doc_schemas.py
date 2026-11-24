from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Literal

from fireside_kernel.errors import ValidationError
from fireside_kernel.text import normalize_name
from pydantic import JsonValue, TypeAdapter
from pydantic import ValidationError as InputError

PropertyKind = Literal["text", "number", "boolean", "select", "list", "object"]


@dataclass(frozen=True, kw_only=True)
class PropertySchema:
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


@dataclass(frozen=True, kw_only=True)
class DocumentTypeSchema:
    key: str
    label: str
    icon: str = "file"
    description: str = ""
    from_rule: bool = False
    default_folder: str = ""
    aliases: tuple[str, ...] = ()
    properties: tuple[PropertySchema, ...] = ()
    body_template: str = ""


@dataclass(frozen=True, kw_only=True)
class RuleDocumentSchema:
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
        if definition.key != "text":
            types[definition.key] = replace(definition, from_rule=True)
    return RuleDocumentSchema(system=system, title=title or system or "World", doc_types=(text, *types.values()))


def base_world_schema() -> RuleDocumentSchema:
    return resolve_rule_schema("")
