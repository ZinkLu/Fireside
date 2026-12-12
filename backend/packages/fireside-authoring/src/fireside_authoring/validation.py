"""Unified invariant checks for authoring proposal operations."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from fireside_docs.body_images import extract_body_asset_ids
from fireside_kernel.errors import ValidationError

from fireside_authoring.table_ui import validate_cards
from fireside_models.authoring import MAX_PROPOSAL_OPERATIONS, Operation, Snapshot
from fireside_models.ids import EntityId
from fireside_models.world import Entity, TableUiMeta

_FIELDS_BY_ACTION: dict[str, frozenset[str]] = {
    "create_entity": frozenset({"name", "body_markdown", "doc_type", "summary", "attributes", "aliases", "meta"}),
    "update_entity": frozenset(
        {"entity_id", "name", "body_markdown", "doc_type", "summary", "attributes", "aliases", "meta"}
    ),
    "update_world": frozenset({"name", "description"}),
    "update_module": frozenset({"name", "description"}),
    "replace_tree": frozenset({"file_tree"}),
}


def _validate_body_asset_refs(entities_by_id: Mapping[EntityId, Entity], op: Operation) -> None:
    if op.body_markdown is None:
        return
    proposed = extract_body_asset_ids(op.body_markdown)
    if not proposed:
        return
    if op.action == "create_entity":
        raise ValidationError(
            "Authoring proposals cannot introduce body image asset references",
            {"asset_ids": sorted(proposed)},
        )
    if op.action == "update_entity":
        before_body = (
            op.before.body_markdown
            if op.before is not None and op.before.body_markdown is not None
            else (entities_by_id[op.entity_id].body_markdown if op.entity_id in entities_by_id else "")
        )
        added = proposed - extract_body_asset_ids(before_body)
        if added:
            raise ValidationError(
                "Authoring proposals cannot add new body image asset references",
                {"entity_id": op.entity_id, "asset_ids": sorted(added)},
            )


def _validate_one(
    snapshot: Snapshot,
    entities_by_id: Mapping[EntityId, Entity],
    op: Operation,
    *,
    allow_deleted: bool,
) -> None:
    fields = set(op.model_dump(exclude_none=True)) - {"action", "before", "merge_status", "conflict"}
    if unused := fields - _FIELDS_BY_ACTION[op.action]:
        raise ValidationError("Unexpected fields for this operation", {"action": op.action, "fields": sorted(unused)})
    if op.name is not None and not op.name.strip():
        raise ValidationError("A name cannot be blank")
    if op.action == "create_entity" and not op.name:
        raise ValidationError("A new document needs a name")
    if op.action == "update_entity":
        if not allow_deleted and op.entity_id not in entities_by_id:
            raise ValidationError("The document is outside the current workspace")
        if not (fields - {"entity_id"}):
            raise ValidationError("The document edit is empty")
    _validate_body_asset_refs(entities_by_id, op)
    if op.action == "replace_tree" and op.file_tree is None:
        raise ValidationError("A tree edit requires file_tree")
    if op.action in ("update_world", "update_module"):
        expected = "update_module" if snapshot.module else "update_world"
        if op.action != expected or (op.name is None and op.description is None):
            raise ValidationError("Invalid workspace metadata edit")


def validate_operations(
    snapshot: Snapshot,
    operations: Sequence[Operation],
    *,
    allow_deleted: bool = False,
    max_operations: int = MAX_PROPOSAL_OPERATIONS,
) -> None:
    """Validate proposal operations against workspace invariants.

    Enforces the union of all staging compilation and apply-time rules:
    - At most `max_operations` (30) operations per proposal.
    - Action-scoped allowed fields only.
    - Non-blank names when provided; `create_entity` requires a name.
    - `update_entity` must reference a workspace document (unless `allow_deleted=True` for merge
      conflict detection) and must edit at least one field beyond `entity_id`.
    - Post-edit body image `asset:<id>` references must be a subset of the original body's refs.
    - `replace_tree` requires `file_tree`.
    - `update_world` / `update_module` must match the snapshot scope and change name or description.
    """
    if len(operations) > max_operations:
        raise ValidationError(f"A proposal can contain at most {max_operations} operations.")
    entities_by_id = {doc.id: doc for doc in snapshot.entities}
    cards = {doc.id: doc for doc in snapshot.entities if doc.doc_type == "table_ui"}
    for index, op in enumerate(operations):
        _validate_one(snapshot, entities_by_id, op, allow_deleted=allow_deleted)
        if op.action not in ("create_entity", "update_entity"):
            continue
        key = op.entity_id or EntityId(f"new:{index}")
        base = entities_by_id.get(key)
        if (op.doc_type or (base.doc_type if base else "text")) == "table_ui":
            meta = op.meta or (base.meta if base and isinstance(base.meta, TableUiMeta) else TableUiMeta())
            cards[key] = Entity(
                id=key,
                container_id=snapshot.world.id,
                name=op.name or "layout",
                doc_type="table_ui",
                attributes=op.attributes if op.attributes is not None else base.attributes if base else {},
                meta=meta,
                avatar_ref=base.avatar_ref if base else None,
                source=base.source if base else None,
                body_markdown=op.body_markdown if op.body_markdown is not None else base.body_markdown if base else "",
            )
        elif op.meta is not None:
            raise ValidationError("Only table_ui accepts layout metadata")
        else:
            cards.pop(key, None)
    validate_cards(cards.values())


__all__ = ["MAX_PROPOSAL_OPERATIONS", "validate_operations"]
