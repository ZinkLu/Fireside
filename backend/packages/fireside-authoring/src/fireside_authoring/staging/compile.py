"""Proposal compilation, change summaries, and completion checks for staged authoring edits."""

from __future__ import annotations

import base64
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import datetime
from typing import TYPE_CHECKING

from fireside_kernel.errors import ValidationError
from pydantic import JsonValue

from fireside_authoring.staging.tree import TreeIndex
from fireside_authoring.validation import validate_operations
from fireside_authoring.workspace import ReadLedger, clip, compact, limited_items
from fireside_models.authoring import AuthoringTarget, BeforeState, Citation, Operation, Proposal, Snapshot
from fireside_models.ids import AuthoringSessionId, EntityId, new_authoring_proposal_id
from fireside_models.world import Entity, TableUiMeta, TreeNode

if TYPE_CHECKING:
    from fireside_authoring.staging.area import StagedBody, StagedCreation, StagedDocument, StagedFields


def encode_bytes(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def compile_file_tree(
    tree_nodes: Sequence[TreeNode],
    new_folder_real_ids: Mapping[str, str],
    existing_entity_ids: Sequence[str],
) -> tuple[TreeNode, ...]:
    """Compile the virtual tree into permanent folder IDs + existing IDs + new:N placeholders."""
    compiled: list[TreeNode] = []
    seen_files: set[str] = set()
    for node in tree_nodes:
        node_id = new_folder_real_ids.get(node.id, node.id)
        parent_id = new_folder_real_ids.get(node.parent_id, node.parent_id) if node.parent_id else None
        compiled.append(TreeNode(id=node_id, kind=node.kind, name=node.name, parent_id=parent_id))
        if node.kind == "file":
            seen_files.add(node_id)
    # Ensure every unfiled existing entity is present so validate_tree passes on replace_tree.
    for eid in existing_entity_ids:
        if eid not in seen_files:
            compiled.append(TreeNode(id=eid, kind="file", parent_id=None))
    return tuple(compiled)


def compile_creation_ops(
    creations: Mapping[str, StagedCreation],
    new_folder_real_ids: Mapping[str, str],
) -> list[Operation]:
    ops: list[Operation] = []
    for temp_id, created in creations.items():
        deps = set(created.linked_temp_ids)
        real_parent_id: str | None = None
        if created.folder_id:
            if created.folder_id in new_folder_real_ids:
                deps.add(created.folder_id)
                real_parent_id = new_folder_real_ids[created.folder_id]
            else:
                real_parent_id = created.folder_id
        ops.append(
            Operation(
                action="create_entity",
                name=created.name,
                doc_type=created.doc_type,
                summary=created.summary or None,
                aliases=created.aliases or None,
                meta=created.meta,
                attributes=created.attributes or None,
                body_markdown=created.current_markdown,
                temp_id=temp_id,
                parent_id=real_parent_id,
                depends_on=tuple(sorted(deps)) or None,
            )
        )
    return ops


def compile_update_ops(
    entities: Mapping[str, Entity],
    bodies: Mapping[EntityId, StagedBody],
    fields: Mapping[EntityId, StagedFields],
    *,
    max_body_update_bytes: int,
) -> list[Operation]:
    ops: list[Operation] = []
    modified_ids = sorted(
        {eid for eid, b in bodies.items() if b.dirty} | {eid for eid, f in fields.items() if not f.is_empty()}
    )
    for eid in modified_ids:
        entity = entities[eid]
        body, fld = bodies.get(eid), fields.get(eid)
        body_dirty = body is not None and body.dirty
        body_base = body_update = body_markdown = None
        deps: set[str] = set()
        if body_dirty:
            if body is None or body.fork is None:
                raise RuntimeError(f"Staged fork missing for modified document {eid}")
            delta = body.fork.export_delta()
            if len(delta) > max_body_update_bytes:
                raise ValidationError(f'Staged delta for "{entity.name}" exceeded {max_body_update_bytes:,} bytes.')
            body_markdown = body.current_markdown
            body_base = encode_bytes(body.base_frontiers)
            body_update = encode_bytes(delta)
            deps.update(body.linked_temp_ids)
        before = BeforeState(
            name=entity.name,
            doc_type=entity.doc_type,
            summary=entity.summary,
            meta=entity.meta if isinstance(entity.meta, TableUiMeta) else None,
            attributes=entity.attributes,
            aliases=entity.aliases,
            body_markdown=body.base_markdown if body is not None else entity.body_markdown,
        )
        ops.append(
            Operation(
                action="update_entity",
                entity_id=eid,
                name=fld.name if fld else None,
                doc_type=fld.doc_type if fld else None,
                summary=fld.summary if fld else None,
                aliases=fld.aliases if fld else None,
                meta=fld.meta if fld else None,
                attributes=fld.attributes if fld else None,
                body_markdown=body_markdown,
                before=before,
                before_seat=entity.seat,
                body_base=body_base,
                body_update=body_update,
                depends_on=tuple(sorted(deps)) or None,
            )
        )
    return ops


def compile_operations(
    snapshot: Snapshot,
    *,
    entities: Mapping[str, Entity],
    creations: Mapping[str, StagedCreation],
    bodies: Mapping[EntityId, StagedBody],
    fields: Mapping[EntityId, StagedFields],
    workspace_fields: Mapping[str, str],
    tree_nodes: Sequence[TreeNode],
    tree_ops: Sequence[dict[str, JsonValue]],
    tree_depends_on: set[str],
    new_folder_real_ids: Mapping[str, str],
    max_body_update_bytes: int,
) -> tuple[Operation, ...]:
    """Compile all staged changes into reviewable Operation objects with server-only CRDT/tree metadata."""
    operations: list[Operation] = [
        *compile_creation_ops(creations, new_folder_real_ids),
        *compile_update_ops(entities, bodies, fields, max_body_update_bytes=max_body_update_bytes),
    ]
    if workspace_fields:
        if snapshot.module is not None:
            operations.append(
                Operation(
                    action="update_module",
                    name=workspace_fields.get("name"),
                    description=workspace_fields.get("description"),
                    before=BeforeState(name=snapshot.module.title, description=snapshot.module.seed),
                )
            )
        else:
            operations.append(
                Operation(
                    action="update_world",
                    name=workspace_fields.get("name"),
                    description=workspace_fields.get("description"),
                    before=BeforeState(name=snapshot.world.name, description=snapshot.world.description),
                )
            )
    if tree_ops:
        operations.append(
            Operation(
                action="replace_tree",
                file_tree=compile_file_tree(tree_nodes, new_folder_real_ids, tuple(entities.keys())),
                before=BeforeState(file_tree=snapshot.world.file_tree),
                tree_ops=tuple(tree_ops),
                depends_on=tuple(sorted(tree_depends_on)) or None,
                provides=tuple(sorted(new_folder_real_ids)) or None,
            )
        )
    return tuple(operations)


def summarize_changes(
    *,
    has_changes: bool,
    creations: Mapping[str, StagedCreation],
    bodies: Mapping[EntityId, StagedBody],
    fields: Mapping[EntityId, StagedFields],
    workspace_fields: Mapping[str, str],
    tree_ops: Sequence[dict[str, JsonValue]],
    idx: TreeIndex,
    doc_path_for: Callable[[str, TreeIndex], str],
    build_doc: Callable[[str, TreeIndex], StagedDocument],
    offset: int,
    page_limit: int,
) -> str:
    if not has_changes:
        return "No staged changes."
    items: list[dict[str, object]] = [
        {
            "action": "create",
            "id": created.temp_id,
            "name": clip(created.name, 100),
            "type": created.doc_type,
            "path": clip(doc_path_for(created.temp_id, idx), 180),
            "body_chars": len(created.current_markdown),
        }
        for created in creations.values()
    ]
    modified_ids = sorted(
        {eid for eid, b in bodies.items() if b.dirty} | {eid for eid, f in fields.items() if not f.is_empty()}
    )
    for eid in modified_ids:
        doc = build_doc(eid, idx)
        body, fld = bodies.get(eid), fields.get(eid)
        changed_fields = [
            k for k in ("name", "doc_type", "summary", "aliases", "attributes") if fld and getattr(fld, k) is not None
        ]
        entry: dict[str, object] = {
            "action": "edit",
            "id": eid,
            "name": clip(doc.name, 100),
            "path": clip(doc.path, 180),
        }
        if body is not None and body.dirty:
            entry["body_delta_chars"] = len(body.current_markdown) - len(body.base_markdown)
            entry["commits"] = body.fork.commit_count if body.fork else 0
        if changed_fields:
            entry["fields"] = changed_fields
        items.append(entry)
    if workspace_fields:
        items.append({"action": "workspace_fields", "fields": sorted(workspace_fields)})
    if tree_ops:
        items.append({"action": "edit_tree", "tree_ops": len(tree_ops)})
    kept = limited_items(items[offset:], max(120, page_limit - 80))
    next_offset = offset + len(kept) if offset + len(kept) < len(items) else None
    return compact({"total": len(items), "next_offset": next_offset, "changes": kept})


def build_completion_check(
    *,
    snapshot: Snapshot,
    bodies: Mapping[EntityId, StagedBody],
    fields: Mapping[EntityId, StagedFields],
    tree_referenced_existing: set[str],
    effective_name: Callable[[str], str],
    has_changes: Callable[[], bool],
    compile_ops: Callable[[Snapshot], tuple[Operation, ...]],
    ledger: ReadLedger,
) -> Callable[[], Awaitable[str | None]]:
    """Belt-and-suspenders check verifying read-before-write, seen-node and proposal compilation invariants."""

    async def verify() -> str | None:
        for eid, body in bodies.items():
            if body.dirty and not ledger.has_read_document(eid):
                return (
                    f'Document "{effective_name(eid)}" ({eid}) was modified without reading it first. '
                    f'Call read_document(doc="{eid}") or discard_changes(doc="{eid}").'
                )
        for eid, fld in fields.items():
            if not fld.is_empty() and not ledger.has_read_header(eid):
                return (
                    f'Fields of "{effective_name(eid)}" ({eid}) were modified without reading its header. '
                    f'Call read_document(doc="{eid}", start_line=1) or discard_changes(doc="{eid}").'
                )
        for node_id in sorted(tree_referenced_existing):
            if not ledger.has_seen(node_id):
                return (
                    f'Tree operation referenced unseen node "{node_id}". '
                    "Inspect folders with list_folder or find_documents first."
                )
        if has_changes():
            try:
                ops = compile_ops(snapshot)
                validate_operations(snapshot, ops)
            except ValidationError as exc:
                return (
                    f"Staged proposal validation failed: {exc.message} "
                    "Inspect staged edits with view_changes and fix or discard_changes on the affected document."
                )
        return None

    return verify


def compile_proposal(
    snapshot: Snapshot,
    operations: tuple[Operation, ...],
    *,
    answer: str,
    target: AuthoringTarget,
    citations: tuple[Citation, ...],
    session_id: AuthoringSessionId | None,
    created_at: datetime,
) -> Proposal:
    validate_operations(snapshot, operations)
    return Proposal(
        id=new_authoring_proposal_id(),
        world_id=snapshot.world.id,
        module_id=snapshot.module.id if snapshot.module else None,
        target=target,
        session_id=session_id,
        status="pending",
        summary=answer,
        operations=operations,
        citations=citations,
        base_revision=snapshot.revision,
        created_at=created_at,
    )


__all__ = [
    "build_completion_check",
    "compile_creation_ops",
    "compile_file_tree",
    "compile_operations",
    "compile_proposal",
    "compile_update_ops",
    "encode_bytes",
    "summarize_changes",
]
