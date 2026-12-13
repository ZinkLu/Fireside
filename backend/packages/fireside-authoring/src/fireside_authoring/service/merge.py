"""Per-document three-way CRDT, field and directory-tree merge planning for B2 apply."""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from fireside_docs.document import LinkCatalog
from fireside_docs.fork import analyze_body_merge, resolve_body_merge_ours
from fireside_docs.markdown_merge import three_way_merge_markdown_ours
from fireside_kernel.errors import ValidationError
from fireside_kernel.text import normalize_name
from pydantic import JsonValue

from fireside_authoring.service.entities import entity_fingerprint
from fireside_authoring.service.references import build_link_catalog
from fireside_authoring.service.worlds import validate_tree
from fireside_models.authoring import BeforeState, Operation, OperationConflict, OperationResolution, Proposal, Snapshot
from fireside_models.ids import EntityId
from fireside_models.world import Entity, StoredBody, TableUiMeta, TreeNode

BodyLoader = Callable[[EntityId], Awaitable[StoredBody | None]]


@dataclass(frozen=True, kw_only=True)
class PlannedOperation:
    """Resolved execution plan for one selected operation under the merge apply strategy."""

    index: int
    status: Literal["clean", "needs_review", "skip"]
    conflict: OperationConflict | None = None
    name: str | None = None
    doc_type: str | None = None
    summary: str | None = None
    aliases: tuple[str, ...] | None = None
    attributes: dict[str, JsonValue] | None = None
    description: str | None = None
    meta: TableUiMeta | None = None
    body_mode: Literal["none", "delta", "replace"] = "none"
    body_delta: bytes | None = None
    body_markdown: str | None = None
    expected_body_frontiers: bytes | None = None
    expected_fingerprint: str | None = None
    tree_mode: Literal["none", "replay", "replace"] = "none"
    resolved_tree: tuple[TreeNode, ...] | None = None


@dataclass(frozen=True, kw_only=True)
class _BodyPlanOutcome:
    clean_mode: Literal["none", "delta", "replace"] = "none"
    delta: bytes | None = None
    conflict_reason: str | None = None
    base_md: str | None = None
    ours_md: str | None = None
    theirs_md: str | None = None
    detail: str | None = None
    live_frontiers: bytes | None = None
    resolved_ours_md: str | None = None
    merged_md: str | None = None


def _hash_payload(payload: object) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def _tree_fingerprint(tree: Sequence[TreeNode]) -> str:
    return _hash_payload([n.model_dump() for n in tree])


def _workspace_fingerprint(name: str, description: str) -> str:
    return _hash_payload({"name": name, "description": description})


def _ours_snapshot(op: Operation) -> BeforeState:
    return BeforeState(
        name=op.name,
        meta=op.meta,
        body_markdown=op.body_markdown,
        doc_type=op.doc_type,
        summary=op.summary,
        attributes=op.attributes,
        aliases=op.aliases,
        description=op.description,
        file_tree=op.file_tree,
    )


def _entity_parent_map(tree: Sequence[TreeNode]) -> dict[str, str | None]:
    return {n.id: n.parent_id for n in tree if n.kind == "file"}


def _name_collides_in_folder(
    name: str,
    parent_id: str | None,
    entities: Sequence[Entity],
    parents: Mapping[str, str | None],
    *,
    exclude_entity_id: EntityId | None = None,
) -> Entity | None:
    target = normalize_name(name)
    for entity in entities:
        if entity.id == exclude_entity_id:
            continue
        if parents.get(entity.id) == parent_id and normalize_name(entity.name) == target:
            return entity
    return None


def _merge_attributes(
    base_attrs: Mapping[str, JsonValue],
    live_attrs: Mapping[str, JsonValue],
    ours_attrs: Mapping[str, JsonValue],
) -> tuple[dict[str, JsonValue], list[str]]:
    merged: dict[str, JsonValue] = dict(live_attrs)
    conflicting_keys: list[str] = []
    for key in sorted(set(base_attrs) | set(live_attrs) | set(ours_attrs)):
        in_base, in_live, in_ours = key in base_attrs, key in live_attrs, key in ours_attrs
        if in_ours == in_base and (not in_ours or ours_attrs[key] == base_attrs[key]):
            continue
        same_as_base = in_live == in_base and (not in_live or live_attrs[key] == base_attrs[key])
        same_as_ours = in_live == in_ours and (not in_live or live_attrs[key] == ours_attrs[key])
        if same_as_base or same_as_ours:
            if not in_ours:
                merged.pop(key, None)
            else:
                merged[key] = ours_attrs[key]
        else:
            conflicting_keys.append(key)
    return merged, conflicting_keys


def _merge_entity_fields(
    op: Operation,
    live: Entity,
    snapshot: Snapshot,
    parents: Mapping[str, str | None],
) -> tuple[dict[str, object], list[str], list[str]]:
    before = op.before
    clean_fields: dict[str, object] = {}
    conflicting: list[str] = []
    details: list[str] = []

    for field_name in ("name", "doc_type", "summary", "aliases", "meta"):
        proposed = getattr(op, field_name)
        if proposed is None:
            continue
        base_val = getattr(before, field_name) if before is not None else None
        live_val = getattr(live, field_name)
        if before is not None and proposed == base_val:
            continue
        if (before is not None and live_val == base_val) or live_val == proposed:
            if live_val != proposed:
                clean_fields[field_name] = proposed
        else:
            conflicting.append(field_name)
            details.append(f'Field "{field_name}" changed concurrently.')

    if op.attributes is not None:
        _merge_entity_attributes_into(op, live, before, clean_fields, conflicting, details)

    proposed_name = clean_fields.get("name")
    if isinstance(proposed_name, str):
        colliding = _name_collides_in_folder(
            proposed_name,
            parents.get(live.id),
            snapshot.entities,
            parents,
            exclude_entity_id=live.id,
        )
        if colliding is not None:
            clean_fields.pop("name", None)
            if "name" not in conflicting:
                conflicting.append("name")
            details.append(f'Another document named "{proposed_name}" already exists in this folder.')

    return clean_fields, conflicting, details


def _merge_entity_attributes_into(
    op: Operation,
    live: Entity,
    before: BeforeState | None,
    clean_fields: dict[str, object],
    conflicting: list[str],
    details: list[str],
) -> None:
    if op.attributes is None:
        return
    if before is None and live.attributes != op.attributes:
        conflicting.append("attributes")
        details.append('Field "attributes" changed concurrently.')
        return
    base_attrs = (before.attributes or {}) if before is not None else {}
    merged_attrs, attr_conflicts = _merge_attributes(base_attrs, live.attributes, op.attributes)
    if attr_conflicts:
        conflicting.append("attributes")
        details.append("Attribute keys changed concurrently: " + ", ".join(attr_conflicts))
    elif merged_attrs != live.attributes:
        clean_fields["attributes"] = merged_attrs


BodyResolutionSource = Literal["crdt", "markdown_fallback", "ours_only"]


def resolve_body_ours(
    base_md: str | None,
    ours_md: str,
    theirs_md: str,
    *,
    stored: StoredBody | None = None,
    base_bytes: bytes | None = None,
    delta_bytes: bytes | None = None,
    catalog: LinkCatalog | None = None,
    fallback: str | None = None,
) -> tuple[str, BodyResolutionSource]:
    """Resolve a conflicting body in favor of ours while preserving non-conflicting live edits.

    Tries Loro container-level resolution when base/delta bytes are supplied, then falls back
    to block-level three-way Markdown merge when a base projection exists, and finally to ours_md.
    """
    if base_bytes is not None and delta_bytes is not None:
        resolved = resolve_body_merge_ours(
            stored.snapshot if stored else b"",
            stored.updates if stored else (),
            base_bytes,
            delta_bytes,
            catalog=catalog,
            markdown_fallback=fallback,
        )
        if resolved is not None:
            return resolved[1], "crdt"
    if base_md is not None:
        return three_way_merge_markdown_ours(base_md, ours_md, theirs_md), "markdown_fallback"
    return ours_md, "ours_only"


async def _merge_entity_body(
    op: Operation,
    live: Entity,
    catalog: LinkCatalog,
    load_body: BodyLoader,
    *,
    resolve_ours: bool = False,
) -> _BodyPlanOutcome:
    before = op.before
    base_md = before.body_markdown if before is not None else None
    if op.body_markdown is None:
        return _BodyPlanOutcome(base_md=base_md, ours_md=None, theirs_md=live.body_markdown)
    if op.body_base is not None and op.body_update is not None:
        stored = await load_body(live.id)
        base_bytes = base64.b64decode(op.body_base)
        delta_bytes = base64.b64decode(op.body_update)
        fallback = base_md if base_md is not None else live.body_markdown
        body_result = analyze_body_merge(
            stored.snapshot if stored else b"",
            stored.updates if stored else (),
            base_bytes,
            delta_bytes,
            catalog=catalog,
            markdown_fallback=fallback,
        )
        if body_result.status == "clean":
            return _BodyPlanOutcome(
                # A changed asset map must be validated against the merged XML atomically.
                clean_mode="replace" if op.meta is not None else "delta",
                merged_md=body_result.merged_markdown,
                delta=delta_bytes if op.meta is None else None,
                base_md=body_result.base_markdown,
                ours_md=body_result.ours_markdown,
                theirs_md=body_result.theirs_markdown,
                live_frontiers=body_result.live_frontiers,
            )
        resolved_ours_md = (
            resolve_body_ours(
                body_result.base_markdown or base_md,
                body_result.ours_markdown or op.body_markdown,
                body_result.theirs_markdown,
                stored=stored,
                base_bytes=base_bytes,
                delta_bytes=delta_bytes,
                catalog=catalog,
                fallback=fallback,
            )[0]
            if resolve_ours
            else None
        )
        return _BodyPlanOutcome(
            conflict_reason=body_result.reason or "body_conflict",
            base_md=body_result.base_markdown if body_result.base_markdown or base_md is None else base_md,
            ours_md=body_result.ours_markdown or op.body_markdown,
            theirs_md=body_result.theirs_markdown,
            detail="Both the proposal and the live document modified the same body section.",
            live_frontiers=body_result.live_frontiers,
            resolved_ours_md=resolved_ours_md,
        )
    if (before is not None and live.body_markdown == before.body_markdown) or live.body_markdown == op.body_markdown:
        return _BodyPlanOutcome(
            clean_mode="replace", base_md=base_md, ours_md=op.body_markdown, theirs_md=live.body_markdown
        )
    resolved_ours_md = resolve_body_ours(base_md, op.body_markdown, live.body_markdown)[0] if resolve_ours else None
    return _BodyPlanOutcome(
        conflict_reason="body_conflict",
        base_md=base_md,
        ours_md=op.body_markdown,
        theirs_md=live.body_markdown,
        detail="The document body changed concurrently and cannot be merged automatically.",
        resolved_ours_md=resolved_ours_md,
    )


def _pick_str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _pick_aliases(value: object) -> tuple[str, ...] | None:
    return value if isinstance(value, tuple) else None


def _pick_attrs(value: object) -> dict[str, JsonValue] | None:
    return value if isinstance(value, dict) else None


def _resolve_update_body(
    op: Operation,
    res: OperationResolution,
    conflict_set: set[str],
    body: _BodyPlanOutcome,
) -> tuple[Literal["none", "delta", "replace"], bytes | None, str | None]:
    if res.choice == "use_proposal":
        if "body_markdown" in conflict_set:
            resolved_md = body.resolved_ours_md if body.resolved_ours_md is not None else op.body_markdown
            return ("replace" if resolved_md is not None else "none"), None, resolved_md
        return (
            body.clean_mode,
            body.delta,
            (
                (body.merged_md if body.merged_md is not None else op.body_markdown)
                if body.clean_mode == "replace"
                else None
            ),
        )
    if res.body_markdown is not None:
        return "replace", None, res.body_markdown
    if "body_markdown" in conflict_set:
        return "none", None, None
    return (
        body.clean_mode,
        body.delta,
        (
            (body.merged_md if body.merged_md is not None else op.body_markdown)
            if body.clean_mode == "replace"
            else None
        ),
    )


def _apply_update_resolution(
    op: Operation,
    res: OperationResolution,
    *,
    clean_fields: Mapping[str, object],
    conflicting_fields: Sequence[str],
    body: _BodyPlanOutcome,
    current_fingerprint: str,
) -> PlannedOperation:
    if res.choice == "keep_current":
        return PlannedOperation(index=res.operation_index, status="skip")
    conflict_set = set(conflicting_fields)
    body_mode, body_delta, body_md = _resolve_update_body(op, res, conflict_set, body)
    expected_frontiers = body.live_frontiers if body_mode == "delta" else None
    expected_fp = current_fingerprint if body_mode != "delta" else None
    if res.choice == "use_proposal":
        return PlannedOperation(
            index=res.operation_index,
            status="clean",
            name=_pick_str(op.name if "name" in conflict_set else clean_fields.get("name")),
            doc_type=_pick_str(op.doc_type if "doc_type" in conflict_set else clean_fields.get("doc_type")),
            summary=_pick_str(op.summary if "summary" in conflict_set else clean_fields.get("summary")),
            aliases=_pick_aliases(op.aliases if "aliases" in conflict_set else clean_fields.get("aliases")),
            meta=op.meta if "meta" in conflict_set or "meta" in clean_fields else None,
            attributes=_pick_attrs(op.attributes if "attributes" in conflict_set else clean_fields.get("attributes")),
            body_mode=body_mode,
            body_delta=body_delta,
            body_markdown=body_md,
            expected_body_frontiers=expected_frontiers,
            expected_fingerprint=expected_fp,
        )
    if res.name is not None and not res.name.strip():
        raise ValidationError("A name cannot be blank")

    def manual_val(field_name: str) -> object:
        supplied = getattr(res, field_name)
        if supplied is not None:
            return supplied
        return None if field_name in conflict_set else clean_fields.get(field_name)

    return PlannedOperation(
        index=res.operation_index,
        status="clean",
        name=_pick_str(manual_val("name")),
        doc_type=_pick_str(manual_val("doc_type")),
        summary=_pick_str(manual_val("summary")),
        aliases=_pick_aliases(manual_val("aliases")),
        attributes=_pick_attrs(manual_val("attributes")),
        meta=op.meta if "meta" in clean_fields else None,
        body_mode=body_mode,
        body_delta=body_delta,
        body_markdown=body_md,
        expected_body_frontiers=expected_frontiers,
        expected_fingerprint=expected_fp,
    )


def _classify_update_conflict(conflicting: Sequence[str], body_reason: str | None, details: Sequence[str]) -> str:
    has_body = "body_markdown" in conflicting
    has_field = any(f != "body_markdown" for f in conflicting)
    if body_reason == "missing_baseline":
        return "missing_baseline"
    if has_body and has_field:
        return "body_and_field_conflict"
    if has_body:
        return "body_conflict"
    if "name" in conflicting and any("already exists" in d for d in details):
        return "name_conflict"
    return "field_conflict"


def _build_update_conflict(
    op: Operation,
    live: Entity,
    fp: str,
    conflicting: Sequence[str],
    details: Sequence[str],
    body: _BodyPlanOutcome,
) -> OperationConflict:
    before = op.before
    has_body = "body_markdown" in conflicting

    def include(field_name: str) -> bool:
        return field_name in conflicting or getattr(op, field_name) is not None

    return OperationConflict(
        reason=_classify_update_conflict(conflicting, body.conflict_reason, details),
        detail=" ".join(details),
        conflicting_fields=tuple(conflicting),
        base=BeforeState(
            name=before.name if before and include("name") else None,
            doc_type=before.doc_type if before and include("doc_type") else None,
            summary=before.summary if before and include("summary") else None,
            aliases=before.aliases if before and include("aliases") else None,
            attributes=before.attributes if before and include("attributes") else None,
            meta=before.meta if before and include("meta") else None,
            body_markdown=body.base_md if has_body else None,
        ),
        ours=BeforeState(
            name=op.name if include("name") else None,
            doc_type=op.doc_type if include("doc_type") else None,
            summary=op.summary if include("summary") else None,
            aliases=op.aliases if include("aliases") else None,
            attributes=op.attributes if include("attributes") else None,
            meta=op.meta if include("meta") else None,
            body_markdown=body.ours_md if has_body else None,
        ),
        theirs=BeforeState(
            name=live.name if include("name") else None,
            doc_type=live.doc_type if include("doc_type") else None,
            summary=live.summary if include("summary") else None,
            aliases=live.aliases if include("aliases") else None,
            attributes=live.attributes if include("attributes") else None,
            meta=live.meta if include("meta") and isinstance(live.meta, TableUiMeta) else None,
            body_markdown=body.theirs_md if has_body else None,
        ),
        current_fingerprint=fp,
    )


def _deleted_entity_plan(index: int, op: Operation, res: OperationResolution | None) -> PlannedOperation:
    if res is not None and res.choice == "keep_current":
        return PlannedOperation(index=index, status="skip")
    if res is not None:
        raise ValidationError("The target document no longer exists. Keep current or regenerate the proposal.")
    return PlannedOperation(
        index=index,
        status="needs_review",
        conflict=OperationConflict(
            reason="entity_deleted",
            detail="The target document was deleted after this proposal was generated.",
            conflicting_fields=(),
            base=op.before,
            ours=_ours_snapshot(op),
            theirs=None,
        ),
    )


async def _plan_update_entity(
    index: int,
    op: Operation,
    snapshot: Snapshot,
    entities_by_id: Mapping[EntityId, Entity],
    parents: Mapping[str, str | None],
    catalog: LinkCatalog,
    load_body: BodyLoader,
    res: OperationResolution | None,
) -> PlannedOperation:
    if op.entity_id is None:
        raise ValidationError("Document update requires entity_id")
    live = entities_by_id.get(op.entity_id)
    if live is None:
        return _deleted_entity_plan(index, op, res)

    fp = entity_fingerprint(live)
    active_res = None if (res is not None and res.expected_fingerprint and res.expected_fingerprint != fp) else res
    clean_fields, conflicting, details = _merge_entity_fields(op, live, snapshot, parents)
    body = await _merge_entity_body(
        op, live, catalog, load_body, resolve_ours=active_res is not None and active_res.choice == "use_proposal"
    )
    if body.conflict_reason is not None:
        conflicting.append("body_markdown")
        if body.detail:
            details.append(body.detail)

    if not conflicting:
        if active_res is not None and active_res.choice == "keep_current":
            return PlannedOperation(index=index, status="skip")
        return PlannedOperation(
            index=index,
            status="clean",
            name=_pick_str(clean_fields.get("name")),
            doc_type=_pick_str(clean_fields.get("doc_type")),
            summary=_pick_str(clean_fields.get("summary")),
            aliases=_pick_aliases(clean_fields.get("aliases")),
            attributes=_pick_attrs(clean_fields.get("attributes")),
            meta=op.meta if "meta" in clean_fields else None,
            body_mode=body.clean_mode,
            body_delta=body.delta,
            body_markdown=(body.merged_md if body.merged_md is not None else op.body_markdown)
            if body.clean_mode == "replace"
            else None,
            expected_body_frontiers=body.live_frontiers if body.clean_mode == "delta" else None,
            expected_fingerprint=fp if body.clean_mode != "delta" else None,
        )

    if active_res is None:
        return PlannedOperation(
            index=index,
            status="needs_review",
            conflict=_build_update_conflict(op, live, fp, conflicting, details, body),
        )
    resolved = _apply_update_resolution(
        op,
        active_res,
        clean_fields=clean_fields,
        conflicting_fields=conflicting,
        body=body,
        current_fingerprint=fp,
    )
    if resolved.status == "clean" and resolved.name is not None:
        colliding = _name_collides_in_folder(
            resolved.name, parents.get(live.id), snapshot.entities, parents, exclude_entity_id=live.id
        )
        if colliding is not None:
            raise ValidationError(
                f'A document named "{resolved.name}" already exists in this folder. Choose another name.'
            )
    return resolved


def _plan_create_entity(
    index: int,
    op: Operation,
    snapshot: Snapshot,
    parents: Mapping[str, str | None],
    incoming_folder_ids: set[str],
    res: OperationResolution | None,
) -> PlannedOperation:
    if res is not None and res.choice == "keep_current":
        return PlannedOperation(index=index, status="skip")
    live_folders = {n.id for n in snapshot.world.file_tree if n.kind == "folder"} | incoming_folder_ids
    manual = res if (res is not None and res.choice == "manual") else None
    name = (manual.name if manual and manual.name is not None else op.name) or ""
    if not name.strip():
        raise ValidationError("A new document needs a name")
    body = manual.body_markdown if manual and manual.body_markdown is not None else op.body_markdown
    doc_type = manual.doc_type if manual and manual.doc_type is not None else op.doc_type
    summary = manual.summary if manual and manual.summary is not None else op.summary
    aliases = manual.aliases if manual and manual.aliases is not None else op.aliases
    attributes = manual.attributes if manual and manual.attributes is not None else op.attributes

    if op.parent_id is not None and op.parent_id not in live_folders:
        if res is not None:
            raise ValidationError("The target parent folder no longer exists. Keep current or regenerate the proposal.")
        return PlannedOperation(
            index=index,
            status="needs_review",
            conflict=OperationConflict(
                reason="missing_parent",
                detail="The target folder for this new document was deleted concurrently.",
                conflicting_fields=("name",),
                base=None,
                ours=_ours_snapshot(op),
                theirs=None,
            ),
        )

    colliding = _name_collides_in_folder(name, op.parent_id, snapshot.entities, parents)
    if colliding is not None:
        if res is not None:
            raise ValidationError(
                f'A document named "{name}" already exists in this folder. Choose another name or keep current.'
            )
        return PlannedOperation(
            index=index,
            status="needs_review",
            conflict=OperationConflict(
                reason="name_conflict",
                detail=f'A document named "{name}" was created concurrently in the same folder.',
                conflicting_fields=("name",),
                base=None,
                ours=_ours_snapshot(op),
                theirs=BeforeState(
                    name=colliding.name,
                    doc_type=colliding.doc_type,
                    summary=colliding.summary,
                    aliases=colliding.aliases,
                    attributes=colliding.attributes,
                    body_markdown=colliding.body_markdown,
                ),
                current_fingerprint=entity_fingerprint(colliding),
            ),
        )
    return PlannedOperation(
        index=index,
        status="clean",
        name=name,
        doc_type=doc_type,
        summary=summary,
        aliases=aliases,
        attributes=attributes,
        body_mode="replace" if body is not None else "none",
        body_markdown=body,
    )


def _apply_workspace_resolution(
    index: int,
    op: Operation,
    res: OperationResolution,
    clean_fields: Mapping[str, str],
    conflicting: Sequence[str],
) -> PlannedOperation:
    if res.choice == "keep_current":
        return PlannedOperation(index=index, status="skip")
    if res.choice == "use_proposal":
        return PlannedOperation(
            index=index,
            status="clean",
            name=op.name if "name" in conflicting else clean_fields.get("name"),
            description=op.description if "description" in conflicting else clean_fields.get("description"),
        )
    if res.name is not None and not res.name.strip():
        raise ValidationError("A name cannot be blank")
    return PlannedOperation(
        index=index,
        status="clean",
        name=res.name if res.name is not None else (None if "name" in conflicting else clean_fields.get("name")),
        description=(
            res.description
            if res.description is not None
            else (None if "description" in conflicting else clean_fields.get("description"))
        ),
    )


def _plan_workspace_update(
    index: int,
    op: Operation,
    snapshot: Snapshot,
    res: OperationResolution | None,
) -> PlannedOperation:
    live_name, live_desc = snapshot.name, snapshot.description
    fp = _workspace_fingerprint(live_name, live_desc)
    active_res = None if (res is not None and res.expected_fingerprint and res.expected_fingerprint != fp) else res
    before = op.before

    clean_fields: dict[str, str] = {}
    conflicting: list[str] = []
    for field_name, live_val in (("name", live_name), ("description", live_desc)):
        proposed = getattr(op, field_name)
        if proposed is None:
            continue
        base_val = getattr(before, field_name) if before is not None else None
        if before is not None and proposed == base_val:
            continue
        if (before is not None and live_val == base_val) or live_val == proposed:
            if live_val != proposed:
                clean_fields[field_name] = proposed
        else:
            conflicting.append(field_name)

    if not conflicting:
        if active_res is not None and active_res.choice == "keep_current":
            return PlannedOperation(index=index, status="skip")
        return PlannedOperation(
            index=index, status="clean", name=clean_fields.get("name"), description=clean_fields.get("description")
        )
    if active_res is not None:
        return _apply_workspace_resolution(index, op, active_res, clean_fields, conflicting)

    return PlannedOperation(
        index=index,
        status="needs_review",
        conflict=OperationConflict(
            reason="field_conflict",
            detail="Workspace metadata changed concurrently on both sides.",
            conflicting_fields=tuple(conflicting),
            base=BeforeState(
                name=before.name if before and "name" in conflicting else None,
                description=before.description if before and "description" in conflicting else None,
            ),
            ours=BeforeState(
                name=op.name if "name" in conflicting else None,
                description=op.description if "description" in conflicting else None,
            ),
            theirs=BeforeState(
                name=live_name if "name" in conflicting else None,
                description=live_desc if "description" in conflicting else None,
            ),
            current_fingerprint=fp,
        ),
    )


@dataclass
class _TreeReplay:
    base_nodes: dict[str, TreeNode]
    live_nodes: dict[str, TreeNode]
    live_entities: Sequence[Entity]
    live_entity_ids: set[str]
    effective_names: dict[str, str]
    virtual_names: dict[str, str]
    renamed_names: dict[str, str]
    temp_map: dict[str, str]
    seeded_folder_ids: frozenset[str]
    nodes: list[TreeNode]
    created_folders: set[str]
    conflicts: list[str] = field(default_factory=list)

    def folders(self) -> dict[str, TreeNode]:
        return {n.id: n for n in self.nodes if n.kind == "folder"}

    def by_id(self) -> dict[str, TreeNode]:
        return {n.id: n for n in self.nodes}

    def children_of(self, parent_id: str | None) -> list[TreeNode]:
        return [n for n in self.nodes if n.parent_id == parent_id]

    def apply_create_folder(self, raw_op: Mapping[str, JsonValue]) -> None:
        folder_id = str(raw_op.get("folder_id") or "")
        name = str(raw_op.get("name") or "")
        parent = str(raw_op.get("parent") or "") or None
        if folder_id in self.seeded_folder_ids and folder_id in self.folders():
            self.created_folders.add(folder_id)
            return
        if parent is not None and parent not in self.folders():
            self.conflicts.append(f'Parent folder "{parent}" was deleted concurrently.')
            return
        if any(c.kind == "folder" and c.name.casefold() == name.casefold() for c in self.children_of(parent)):
            self.conflicts.append(f'Folder "{name}" already exists in the target parent folder.')
            return
        self.nodes.append(TreeNode(id=folder_id, kind="folder", name=name, parent_id=parent))
        self.created_folders.add(folder_id)

    def _resolve_move_ids(self, items: Sequence[str], current_map: Mapping[str, TreeNode]) -> list[str] | None:
        resolved: list[str] = []
        for raw_id in items:
            if raw_id.startswith("new:"):
                target_id = self.temp_map.get(raw_id) or (raw_id if raw_id in self.virtual_names else None)
                if target_id is not None:
                    resolved.append(target_id)
                continue
            if raw_id in self.created_folders:
                if raw_id not in current_map:
                    self.conflicts.append(f'Folder "{raw_id}" is no longer present.')
                    return None
                resolved.append(raw_id)
                continue
            if not self._check_existing_move_node(raw_id, current_map):
                return None
            resolved.append(raw_id)
        return resolved

    def _check_existing_move_node(self, raw_id: str, current_map: Mapping[str, TreeNode]) -> bool:
        if raw_id not in current_map or (current_map[raw_id].kind == "file" and raw_id not in self.live_entity_ids):
            self.conflicts.append(f'Item "{raw_id}" was deleted concurrently.')
            return False
        base_node = self.base_nodes.get(raw_id)
        live_node = self.live_nodes.get(raw_id)
        if base_node is not None and live_node is not None:
            if live_node.parent_id != base_node.parent_id:
                label = self.effective_names.get(raw_id, live_node.name or raw_id)
                self.conflicts.append(f'Item "{label}" was moved concurrently.')
                return False
            if live_node.kind == "folder" and live_node.name != base_node.name:
                self.conflicts.append(f'Folder "{live_node.name}" was renamed concurrently.')
                return False
        return True

    def _check_move_cycles(
        self, resolved_ids: Sequence[str], dest: str | None, current_map: Mapping[str, TreeNode]
    ) -> bool:
        folders = self.folders()
        for mid in resolved_ids:
            if current_map[mid].kind != "folder":
                continue
            cursor, visited = dest, set[str]()
            while cursor is not None and cursor not in visited:
                if cursor == mid:
                    self.conflicts.append(f'Moving folder "{current_map[mid].name}" would create a cycle.')
                    return False
                visited.add(cursor)
                parent_folder = folders.get(cursor)
                cursor = parent_folder.parent_id if parent_folder is not None else None
        return True

    def _check_move_names(
        self, resolved_ids: Sequence[str], dest: str | None, current_map: Mapping[str, TreeNode]
    ) -> bool:
        moving = set(resolved_ids)
        dest_folders = {c.name.casefold() for c in self.children_of(dest) if c.kind == "folder" and c.id not in moving}
        dest_files = {
            normalize_name(self.effective_names[c.id])
            for c in self.children_of(dest)
            if c.kind == "file" and c.id not in moving and c.id in self.effective_names
        }
        for mid in resolved_ids:
            node = current_map[mid]
            if node.kind == "folder":
                if node.name.casefold() in dest_folders:
                    self.conflicts.append(f'Destination already contains a folder named "{node.name}".')
                    return False
                dest_folders.add(node.name.casefold())
            elif mid in self.effective_names:
                norm = normalize_name(self.effective_names[mid])
                if norm in dest_files:
                    self.conflicts.append(
                        f'Destination already contains a document named "{self.effective_names[mid]}".'
                    )
                    return False
                dest_files.add(norm)
        return True

    def apply_move(self, raw_op: Mapping[str, JsonValue]) -> None:
        dest = str(raw_op.get("to") or "") or None
        before_raw = str(raw_op.get("before") or "")
        raw_items = raw_op.get("items")
        items = [str(x) for x in raw_items] if isinstance(raw_items, list) else []
        if dest is not None and dest not in self.folders():
            self.conflicts.append(f'Destination folder "{dest}" was deleted concurrently.')
            return
        current_map = self.by_id()
        resolved_ids = self._resolve_move_ids(items, current_map)
        if not resolved_ids:
            return
        if not self._check_move_cycles(resolved_ids, dest, current_map):
            return
        if not self._check_move_names(resolved_ids, dest, current_map):
            return

        before_id: str | None = None
        if before_raw:
            before_id = (
                self.temp_map.get(before_raw) or (before_raw if before_raw in self.virtual_names else None)
                if before_raw.startswith("new:")
                else before_raw
            )
            if before_id is not None:
                anchor = current_map.get(before_id)
                if anchor is None or anchor.parent_id != dest:
                    self.conflicts.append(f'Anchor item "{before_raw}" is no longer in the destination folder.')
                    return

        moving = set(resolved_ids)
        moved_nodes = [current_map[mid].model_copy(update={"parent_id": dest}) for mid in resolved_ids]
        self.nodes = [n for n in self.nodes if n.id not in moving]
        if before_id is not None:
            insert_at = next((i for i, n in enumerate(self.nodes) if n.id == before_id), None)
            if insert_at is None:
                self.conflicts.append(f'Anchor item "{before_raw}" is no longer in the destination folder.')
                return
            self.nodes[insert_at:insert_at] = moved_nodes
        else:
            self.nodes.extend(moved_nodes)

    def apply_rename_folder(self, raw_op: Mapping[str, JsonValue]) -> None:
        folder_id = str(raw_op.get("folder") or "")
        new_name = str(raw_op.get("name") or "")
        target_folder = self.folders().get(folder_id)
        if target_folder is None:
            self.conflicts.append(f'Folder "{folder_id}" was deleted concurrently.')
            return
        if folder_id not in self.created_folders:
            base_node = self.base_nodes.get(folder_id)
            live_node = self.live_nodes.get(folder_id)
            if base_node is not None and live_node is not None:
                if live_node.name != base_node.name and live_node.name != new_name:
                    self.conflicts.append(f'Folder "{base_node.name}" was renamed concurrently to "{live_node.name}".')
                    return
                if live_node.parent_id != base_node.parent_id:
                    self.conflicts.append(f'Folder "{live_node.name}" was moved concurrently.')
                    return
        if any(
            c.kind == "folder" and c.id != folder_id and c.name.casefold() == new_name.casefold()
            for c in self.children_of(target_folder.parent_id)
        ):
            self.conflicts.append(f'A folder named "{new_name}" already exists in the same parent folder.')
            return
        self.nodes = [n.model_copy(update={"name": new_name}) if n.id == folder_id else n for n in self.nodes]

    def apply_delete_folder(self, raw_op: Mapping[str, JsonValue]) -> None:
        folder_id = str(raw_op.get("folder") or "")
        target_folder = self.folders().get(folder_id)
        if target_folder is None:
            self.conflicts.append(f'Folder "{folder_id}" was already deleted concurrently.')
            return
        if folder_id not in self.created_folders:
            base_node = self.base_nodes.get(folder_id)
            live_node = self.live_nodes.get(folder_id)
            if (
                base_node is not None
                and live_node is not None
                and (live_node.name != base_node.name or live_node.parent_id != base_node.parent_id)
            ):
                self.conflicts.append(f'Folder "{live_node.name}" was modified concurrently.')
                return
        if self.children_of(folder_id):
            self.conflicts.append(f'Folder "{target_folder.name}" is no longer empty.')
            return
        self.nodes = [n for n in self.nodes if n.id != folder_id]

    def finalize(self) -> tuple[tuple[TreeNode, ...] | None, list[str]]:
        if self.conflicts:
            return None, self.conflicts
        real_nodes = tuple(n for n in self.nodes if not n.id.startswith("new:"))
        expected_files = self.live_entity_ids
        present_files = {n.id for n in real_nodes if n.kind == "file"}
        if present_files != expected_files:
            extra = [TreeNode(id=eid, kind="file", parent_id=None) for eid in sorted(expected_files - present_files)]
            real_nodes = tuple(n for n in real_nodes if n.kind == "folder" or n.id in expected_files) + tuple(extra)
        renamed_entities = [
            e.model_copy(update={"name": self.renamed_names[str(e.id)]}) if str(e.id) in self.renamed_names else e
            for e in self.live_entities
        ]
        try:
            validate_tree(real_nodes, expected_files, entities=renamed_entities)
        except ValidationError as exc:
            return None, [exc.message]
        return real_nodes, []


def replay_tree_ops(
    tree_ops: Sequence[Mapping[str, JsonValue]],
    *,
    base_tree: Sequence[TreeNode],
    live_tree: Sequence[TreeNode],
    live_entities: Sequence[Entity],
    temp_id_map: Mapping[str, str] | None = None,
    virtual_file_names: Mapping[str, str] | None = None,
    renamed_entity_names: Mapping[str, str] | None = None,
    seeded_folder_ids: frozenset[str] = frozenset(),
) -> tuple[tuple[TreeNode, ...] | None, list[str]]:
    """Replay staged intent tree_ops onto live_tree, detecting concurrent same-node conflicts."""
    virtual_names = dict(virtual_file_names) if virtual_file_names else {}
    renamed_names = dict(renamed_entity_names) if renamed_entity_names else {}
    effective_names: dict[str, str] = {str(e.id): e.name for e in live_entities}
    effective_names.update(renamed_names)
    effective_names.update(virtual_names)

    nodes = list(live_tree)
    existing_ids = {n.id for n in nodes}
    for v_id in virtual_names:
        if v_id not in existing_ids:
            nodes.append(TreeNode(id=v_id, kind="file", parent_id=None))
            existing_ids.add(v_id)

    replay = _TreeReplay(
        base_nodes={n.id: n for n in base_tree},
        live_nodes={n.id: n for n in live_tree},
        live_entities=live_entities,
        live_entity_ids={str(e.id) for e in live_entities},
        effective_names=effective_names,
        virtual_names=virtual_names,
        renamed_names=renamed_names,
        temp_map=dict(temp_id_map) if temp_id_map else {},
        seeded_folder_ids=seeded_folder_ids,
        nodes=nodes,
        created_folders=set(seeded_folder_ids),
    )
    dispatch = {
        "create_folder": replay.apply_create_folder,
        "move": replay.apply_move,
        "rename_folder": replay.apply_rename_folder,
        "delete_folder": replay.apply_delete_folder,
    }
    for raw_op in tree_ops:
        handler = dispatch.get(str(raw_op.get("op") or ""))
        if handler is not None:
            handler(raw_op)
    return replay.finalize()


def reconcile_file_tree(
    target_tree: Sequence[TreeNode],
    *,
    live_tree: Sequence[TreeNode],
    live_entities: Sequence[Entity],
    temp_id_map: Mapping[str, EntityId] | None = None,
) -> tuple[TreeNode, ...]:
    """Adapt an author-chosen file_tree to the current live entities without dropping concurrently added docs."""
    live_entity_ids = {str(e.id) for e in live_entities}
    live_map = {n.id: n for n in live_tree}
    temp_map: dict[str, EntityId] = dict(temp_id_map) if temp_id_map else {}

    resolved: list[TreeNode] = []
    seen_ids: set[str] = set()
    for node in target_tree:
        if node.kind == "folder":
            if node.id not in seen_ids:
                resolved.append(node)
                seen_ids.add(node.id)
        else:
            mapped_id = temp_map.get(node.id) if node.id.startswith("new:") else node.id
            if mapped_id is None or mapped_id not in live_entity_ids or mapped_id in seen_ids:
                continue
            resolved.append(node.model_copy(update={"id": mapped_id}))
            seen_ids.add(mapped_id)

    valid_folders = {n.id for n in resolved if n.kind == "folder"}
    for entity in live_entities:
        eid = str(entity.id)
        if eid not in seen_ids:
            live_node = live_map.get(eid)
            parent = live_node.parent_id if (live_node and live_node.parent_id in valid_folders) else None
            resolved.append(TreeNode(id=eid, kind="file", parent_id=parent))
            seen_ids.add(eid)
    return tuple(resolved)


def _plan_replace_tree(
    index: int,
    op: Operation,
    snapshot: Snapshot,
    virtual_file_names: Mapping[str, str],
    renamed_entity_names: Mapping[str, str],
    res: OperationResolution | None,
) -> PlannedOperation:
    base_tree = op.before.file_tree if op.before and op.before.file_tree is not None else ()
    live_tree = snapshot.world.file_tree
    fp = _tree_fingerprint(live_tree)
    active_res = None if (res is not None and res.expected_fingerprint and res.expected_fingerprint != fp) else res

    if op.tree_ops:
        replayed, conflicts = replay_tree_ops(
            op.tree_ops,
            base_tree=base_tree,
            live_tree=live_tree,
            live_entities=snapshot.entities,
            virtual_file_names=virtual_file_names,
            renamed_entity_names=renamed_entity_names,
        )
        if not conflicts and replayed is not None:
            if active_res is not None and active_res.choice == "keep_current":
                return PlannedOperation(index=index, status="skip")
            return PlannedOperation(index=index, status="clean", tree_mode="replay")
        detail = " ".join(conflicts)
    else:
        if live_tree == base_tree:
            if active_res is not None and active_res.choice == "keep_current":
                return PlannedOperation(index=index, status="skip")
            return PlannedOperation(index=index, status="clean", tree_mode="replace", resolved_tree=op.file_tree)
        detail = "The directory tree changed concurrently and cannot be merged automatically."

    if active_res is not None:
        if active_res.choice == "keep_current":
            return PlannedOperation(index=index, status="skip")
        if active_res.choice == "use_proposal":
            return PlannedOperation(index=index, status="clean", tree_mode="replace", resolved_tree=op.file_tree)
        if active_res.file_tree is None:
            raise ValidationError("Manual tree resolution requires file_tree.")
        return PlannedOperation(index=index, status="clean", tree_mode="replace", resolved_tree=active_res.file_tree)

    return PlannedOperation(
        index=index,
        status="needs_review",
        conflict=OperationConflict(
            reason="tree_conflict",
            detail=detail,
            conflicting_fields=("file_tree",),
            base=BeforeState(file_tree=base_tree),
            ours=BeforeState(file_tree=op.file_tree),
            theirs=BeforeState(file_tree=live_tree),
            current_fingerprint=fp,
        ),
    )


def _index_resolutions(
    indexes: Sequence[int], resolutions: Sequence[OperationResolution]
) -> dict[int, OperationResolution]:
    res_by_index: dict[int, OperationResolution] = {}
    selected_set = set(indexes)
    for res in resolutions:
        if res.operation_index not in selected_set:
            raise ValidationError(
                f"Resolution references unselected operation #{res.operation_index + 1}.",
                {"operation_index": res.operation_index},
            )
        if res.operation_index in res_by_index:
            raise ValidationError(f"Duplicate resolution for operation #{res.operation_index + 1}.")
        res_by_index[res.operation_index] = res
    return res_by_index


def _collect_incoming_folders(
    proposal: Proposal, indexes: Sequence[int], res_by_index: Mapping[int, OperationResolution]
) -> set[str]:
    folder_ids: set[str] = set()
    for idx in indexes:
        op = proposal.operations[idx]
        res = res_by_index.get(idx)
        if op.action == "replace_tree" and not (res is not None and res.choice == "keep_current"):
            folder_ids.update(node.id for node in op.file_tree or () if node.kind == "folder")
    return folder_ids


async def plan_merge(
    proposal: Proposal,
    snapshot: Snapshot,
    indexes: Sequence[int],
    *,
    load_body: BodyLoader,
    resolutions: Sequence[OperationResolution] = (),
) -> dict[int, PlannedOperation]:
    """Evaluate each selected operation against the live workspace and return per-operation merge plans."""
    res_by_index = _index_resolutions(indexes, resolutions)
    entities_by_id = {e.id: e for e in snapshot.entities}
    parents = _entity_parent_map(snapshot.world.file_tree)
    catalog = build_link_catalog(snapshot.entities, snapshot.world.file_tree)
    incoming_folder_ids = _collect_incoming_folders(proposal, indexes, res_by_index)

    plans: dict[int, PlannedOperation] = {}
    virtual_file_names: dict[str, str] = {}
    renamed_entity_names: dict[str, str] = {}

    for idx in indexes:
        op = proposal.operations[idx]
        res = res_by_index.get(idx)
        if op.action == "create_entity":
            plan = _plan_create_entity(idx, op, snapshot, parents, incoming_folder_ids, res)
            plans[idx] = plan
            if plan.status != "skip" and op.temp_id and plan.name:
                virtual_file_names[op.temp_id] = plan.name
        elif op.action == "update_entity":
            plan = await _plan_update_entity(idx, op, snapshot, entities_by_id, parents, catalog, load_body, res)
            plans[idx] = plan
            if plan.status == "clean" and op.entity_id is not None and plan.name is not None:
                renamed_entity_names[str(op.entity_id)] = plan.name
        elif op.action in ("update_world", "update_module"):
            plans[idx] = _plan_workspace_update(idx, op, snapshot, res)

    for idx in indexes:
        op = proposal.operations[idx]
        if op.action == "replace_tree":
            plans[idx] = _plan_replace_tree(
                idx, op, snapshot, virtual_file_names, renamed_entity_names, res_by_index.get(idx)
            )
    return plans


__all__ = [
    "BodyResolutionSource",
    "PlannedOperation",
    "plan_merge",
    "reconcile_file_tree",
    "replay_tree_ops",
    "resolve_body_ours",
]
