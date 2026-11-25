"""Unified invariant checks for authoring proposal operations."""

from __future__ import annotations

from collections.abc import Sequence

from fireside_kernel.errors import ValidationError
from fireside_kernel.ids import EntityId

from fireside_authoring.domain.model import MAX_PROPOSAL_OPERATIONS, Operation, Snapshot

_FIELDS_BY_ACTION: dict[str, frozenset[str]] = {
    "create_entity": frozenset({"name", "body_markdown", "doc_type", "summary", "attributes", "aliases"}),
    "update_entity": frozenset({"entity_id", "name", "body_markdown", "doc_type", "summary", "attributes", "aliases"}),
    "update_world": frozenset({"name", "description"}),
    "update_module": frozenset({"name", "description"}),
    "replace_tree": frozenset({"file_tree"}),
}


def _validate_one(
    snapshot: Snapshot,
    document_ids: set[EntityId],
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
        if not allow_deleted and op.entity_id not in document_ids:
            raise ValidationError("The document is outside the current workspace")
        if not (fields - {"entity_id"}):
            raise ValidationError("The document edit is empty")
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
    - `replace_tree` requires `file_tree`.
    - `update_world` / `update_module` must match the snapshot scope and change name or description.
    """
    if len(operations) > max_operations:
        raise ValidationError(f"A proposal can contain at most {max_operations} operations.")
    document_ids = {doc.id for doc in snapshot.entities}
    for op in operations:
        _validate_one(snapshot, document_ids, op, allow_deleted=allow_deleted)


__all__ = ["MAX_PROPOSAL_OPERATIONS", "validate_operations"]
