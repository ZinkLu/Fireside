"""Live document attributes: frozen document values overlaid by the game's runtime state."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence

from fireside_kernel.errors import ValidationError
from fireside_kernel.text import normalize_name
from pydantic import JsonValue

from fireside_models.module import ModuleContent
from fireside_models.play import Seat, StateItem
from fireside_models.rule import PropertySchema, RuleSnapshot
from fireside_models.world import Entity, document_paths


def state_overlay(rows: Iterable[StateItem]) -> dict[str, dict[str, JsonValue]]:
    """Group runtime values by document key. Legacy shared game state sits under the empty key, which no document
    has, so a lookup by document never reads it."""
    overlay: dict[str, dict[str, JsonValue]] = {}
    for row in rows:
        overlay.setdefault(row.doc_key, {})[row.key] = row.value
    return overlay


def live_attributes(entity: Entity, overlay: Mapping[str, Mapping[str, JsonValue]]) -> dict[str, JsonValue]:
    return {**entity.attributes, **overlay.get(entity.id, {})}


def state_property(snapshot: RuleSnapshot | None, doc: Entity, key: str) -> PropertySchema | None:
    if snapshot is None:
        return None
    wanted_type = normalize_name(doc.doc_type)
    definition = next((d for d in snapshot.doc_types if normalize_name(d.key) == wanted_type), None)
    if definition is None:
        return None
    wanted = normalize_name(key)
    return next((p for p in definition.properties if normalize_name(p.key) == wanted), None) or next(
        (p for p in definition.properties if any(normalize_name(a) == wanted for a in p.aliases)), None
    )


def checked_attribute(snapshot: RuleSnapshot | None, doc: Entity, key: str, value: JsonValue) -> str:
    """Validate a runtime value against the rule's property schema and return the attribute key to store.

    The key the frozen document already uses wins, so the overlay replaces that value instead of shadowing it.
    Keys without a declared property are free-form runtime attributes. A null value clears the runtime override.
    """
    prop = state_property(snapshot, doc, key)
    names = {normalize_name(key)} | ({normalize_name(n) for n in (prop.key, *prop.aliases)} if prop else set())
    stored = next((k for k in doc.attributes if k == key), None) or next(
        (k for k in doc.attributes if normalize_name(k) in names), None
    )
    if prop is not None and value is not None:
        if not prop.accepts(value):
            raise ValidationError(f'Attribute "{prop.key}" of {doc.name} expects a {prop.kind} value.')
        if prop.kind == "select" and prop.options and value not in prop.options:
            raise ValidationError(f'Attribute "{prop.key}" of {doc.name} must be one of {list(prop.options)}.')
    return stored or (prop.key if prop else key)


def module_doc_refs(content: ModuleContent) -> dict[str, Entity]:
    """Every unambiguous reference to a module document: its path, then unique names and aliases."""
    dirs = document_paths(content.file_tree)
    refs = {"/".join((*dirs.get(e.id, ()), e.name)): e for e in content.play_entities}
    counts = Counter(normalize_name(n) for e in content.play_entities for n in {e.name, *e.aliases})
    for entity in content.play_entities:
        for ref in (entity.name, *entity.aliases):
            if counts[normalize_name(ref)] == 1:
                refs.setdefault(ref, entity)
    return refs


def calculation_docs(refs: Mapping[str, Entity], rows: Sequence[StateItem]) -> dict[str, dict[str, JsonValue]]:
    """Live attributes of module documents keyed by every unambiguous reference, paths first, for a calculation to read.
    All references to one document share its one dict, and set_doc may name the document by any of them."""
    overlay = state_overlay(rows)
    documents: dict[str, dict[str, JsonValue]] = {}
    for entity in refs.values():
        if entity.id not in documents:
            documents[entity.id] = live_attributes(entity, overlay)
    return {ref: documents[entity.id] for ref, entity in refs.items()}


def live_state_by_doc(
    content: ModuleContent, seats: Sequence[Seat], rows: Sequence[StateItem]
) -> dict[str, dict[str, JsonValue]]:
    """The runtime values play has set: the changed attributes of each document, by path.

    Frozen values are left out; agents read documents for those. A table opened before state was kept by document may
    still hold the values of a seat without a character document under that seat, named after it. Rows that name no
    document, such as legacy shared game state, are left out.
    """
    dirs = document_paths(content.file_tree)
    names: dict[str, str] = {s.id: s.name for s in seats}
    for entity in content.play_entities:
        names[entity.id] = "/".join((*dirs.get(entity.id, ()), entity.name))
    return {name: values for key, values in state_overlay(rows).items() if (name := names.get(key)) is not None}


__all__ = [
    "calculation_docs",
    "checked_attribute",
    "live_attributes",
    "live_state_by_doc",
    "module_doc_refs",
    "state_overlay",
]
