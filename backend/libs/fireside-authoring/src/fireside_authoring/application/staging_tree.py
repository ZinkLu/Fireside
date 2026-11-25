"""Virtual directory tree indexing, resolution, and atomic batch operations for staging."""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field, replace
from typing import Literal

from fireside_kernel.errors import ValidationError
from fireside_kernel.text import normalize_name
from fireside_world.domain.model import TreeNode
from fireside_world.domain.modules import document_paths
from pydantic import BaseModel, ConfigDict, JsonValue

from fireside_authoring.application.workspace import UNFILED, ReadLedger, clip, compact, fit_metadata, limited_items


class TreeOperationInput(BaseModel):
    """One intent-level directory tree operation."""

    model_config = ConfigDict(extra="forbid")
    op: Literal["create_folder", "move", "rename_folder", "delete_folder"]
    name: str | None = None
    parent: str | None = None
    items: list[str] | None = None
    to: str | None = None
    before: str | None = None
    folder: str | None = None


@dataclass
class TreeBatchState:
    nodes: list[TreeNode]
    folder_counter: int
    new_folders: dict[str, str]
    ledger: ReadLedger
    ops: list[dict[str, JsonValue]] = field(default_factory=list)
    created_folders: list[tuple[str, str]] = field(default_factory=list)
    depends_on: set[str] = field(default_factory=set)
    referenced_existing: set[str] = field(default_factory=set)
    affected_folders: list[str] = field(default_factory=list)

    def mark_affected(self, folder_id: str) -> None:
        if folder_id not in self.affected_folders:
            self.affected_folders.append(folder_id)

    def require_seen(self, node_id: str, error_msg: str) -> None:
        if not (self.ledger.has_seen(node_id) or node_id in self.new_folders):
            raise ValidationError(error_msg)
        if not node_id.startswith("new:") and node_id not in self.new_folders:
            self.referenced_existing.add(node_id)


@dataclass(frozen=True)
class TreeIndex:
    folders: dict[str, TreeNode]
    folder_paths: dict[str, str]
    children: dict[str, list[str]]
    parents: dict[str, str]
    doc_counts: Counter[str]
    folder_counts: Counter[str]
    unfiled: str | None


def validate_folder_name(name: str) -> str:
    clean = name.strip()
    if not clean or clean in (".", "..") or "/" in clean or "\\" in clean:
        raise ValidationError("Folder name must be non-empty and cannot contain path separators.")
    return clean


def build_tree_index(nodes: Sequence[TreeNode], all_doc_keys: Sequence[str]) -> TreeIndex:
    tree = tuple(nodes)
    all_docs = set(all_doc_keys)
    folders: dict[str, TreeNode] = {n.id: n for n in tree if n.kind == "folder"}
    folder_paths = {i: "/".join(parts) for i, parts in document_paths(tree, kind="folder").items()}
    children: dict[str, list[str]] = defaultdict(list)
    parents: dict[str, str] = {}
    for node in tree:
        if node.kind == "file" and node.id not in all_docs:
            continue
        parents[node.id] = node.parent_id or ""
        children[node.parent_id or ""].append(node.id)
    missing = [doc_id for doc_id in all_doc_keys if doc_id not in parents]
    unfiled: str | None = None
    if missing:
        key = UNFILED
        while key in parents or key in all_docs or key in folder_paths.values():
            key += "_"
        unfiled = key
        folders[key] = TreeNode(id=key, name=UNFILED, kind="folder")
        folder_paths[key] = key
        children[""].append(key)
        children[key] = missing
        parents.update(dict.fromkeys(missing, key))
    doc_counts: Counter[str] = Counter()
    folder_counts: Counter[str] = Counter()
    for entries, counts in ((all_docs, doc_counts), (folders, folder_counts)):
        for entry in entries:
            parent = parents.get(entry)
            visited: set[str] = set()
            while parent and parent not in visited:
                visited.add(parent)
                counts[parent] += 1
                parent = parents.get(parent)
    return TreeIndex(
        folders=folders,
        folder_paths=folder_paths,
        children=children,
        parents=parents,
        doc_counts=doc_counts,
        folder_counts=folder_counts,
        unfiled=unfiled,
    )


def folder_parts_of(doc_key: str, idx: TreeIndex) -> tuple[str, ...]:
    parent = idx.parents.get(doc_key, "")
    if not parent or parent == idx.unfiled:
        return ()
    path = idx.folder_paths.get(parent, "")
    return tuple(path.split("/")) if path else ()


def doc_path(doc_key: str, effective_name: Callable[[str], str], idx: TreeIndex) -> str:
    parent = idx.parents.get(doc_key, "")
    folder_path = idx.folder_paths.get(parent, "")
    name = effective_name(doc_key)
    return f"{folder_path}/{name}" if folder_path else name


def folder_card(folder_id: str, idx: TreeIndex) -> dict[str, object]:
    return {
        "id": folder_id,
        "kind": "folder",
        "name": clip(idx.folders[folder_id].name, 100),
        "documents": idx.doc_counts[folder_id],
        "folders": idx.folder_counts[folder_id],
        **({"virtual": True} if folder_id == idx.unfiled else {}),
    }


def resolve_folder(ref: str, idx: TreeIndex, *, allow_unfiled: bool = True) -> str:
    if ref in idx.folders:
        if not allow_unfiled and ref == idx.unfiled:
            raise ValidationError("Cannot target the virtual __unfiled__ folder.")
        return ref
    path = ref.strip("/").casefold()
    if not path:
        return ""
    for key, name in idx.folder_paths.items():
        if name.casefold() == path:
            if not allow_unfiled and key == idx.unfiled:
                raise ValidationError("Cannot target the virtual __unfiled__ folder.")
            return key
    raise ValidationError("Unknown folder. Use list_folder to browse from the root.")


def resolve_document_key(
    ref: str,
    *,
    all_doc_keys: Sequence[str],
    creation_keys: Collection[str],
    existing_keys: Collection[str],
    effective_name: Callable[[str], str],
    idx: TreeIndex,
) -> str:
    cleaned = ref.removeprefix("doc:") if ref.startswith("doc:") else ref
    if cleaned in creation_keys:
        return cleaned
    if cleaned in existing_keys:
        return cleaned
    key = normalize_name(cleaned.strip("/"))
    matches: list[str] = []
    for doc_key in all_doc_keys:
        name = effective_name(doc_key)
        path = doc_path(doc_key, effective_name, idx)
        if normalize_name(path) == key or ("/" not in cleaned and normalize_name(name) == key):
            matches.append(doc_key)
    if len(matches) == 1:
        return matches[0]
    if matches:
        choices = [{"id": k, "path": clip(doc_path(k, effective_name, idx), 100)} for k in matches[:5]]
        raise ValidationError("Ambiguous document. Use a candidate ID: " + compact(choices))
    raise ValidationError("This document is outside the workspace or its name was not found")


def resolve_tree_item(
    ref: str,
    *,
    all_doc_keys: Sequence[str],
    creation_keys: Collection[str],
    existing_keys: Collection[str],
    effective_name: Callable[[str], str],
    idx: TreeIndex,
) -> tuple[str, Literal["folder", "file"]]:
    if ref.startswith("doc:"):
        return (
            resolve_document_key(
                ref,
                all_doc_keys=all_doc_keys,
                creation_keys=creation_keys,
                existing_keys=existing_keys,
                effective_name=effective_name,
                idx=idx,
            ),
            "file",
        )
    if ref in idx.folders:
        if ref == idx.unfiled:
            raise ValidationError("Cannot move the virtual __unfiled__ folder.")
        return ref, "folder"
    if ref in creation_keys or ref in existing_keys:
        return ref, "file"
    # Try folder path match first if exact folder path exists, else document resolution.
    folder_matches = [
        key
        for key, path in idx.folder_paths.items()
        if key != idx.unfiled and path.casefold() == ref.strip("/").casefold()
    ]
    if len(folder_matches) == 1:
        # Check if a document also has the exact same path/name.
        try:
            doc_match = resolve_document_key(
                ref,
                all_doc_keys=all_doc_keys,
                creation_keys=creation_keys,
                existing_keys=existing_keys,
                effective_name=effective_name,
                idx=idx,
            )
        except ValidationError:
            return folder_matches[0], "folder"
        raise ValidationError(
            f'Ambiguous reference "{ref}" matches both folder {folder_matches[0]} and document {doc_match}. '
            "Use an explicit ID."
        )
    return (
        resolve_document_key(
            ref,
            all_doc_keys=all_doc_keys,
            creation_keys=creation_keys,
            existing_keys=existing_keys,
            effective_name=effective_name,
            idx=idx,
        ),
        "file",
    )


def check_unique_name_in_folder(
    name: str,
    parent_id: str | None,
    *,
    all_doc_keys: Sequence[str],
    effective_name: Callable[[str], str],
    idx: TreeIndex,
    exclude_doc_key: str | None = None,
) -> None:
    target_parent = parent_id or ""
    target_norm = normalize_name(name)
    for doc_key in all_doc_keys:
        if doc_key == exclude_doc_key:
            continue
        other_parent = idx.parents.get(doc_key, "")
        if other_parent == idx.unfiled:
            other_parent = ""
        if other_parent == target_parent and normalize_name(effective_name(doc_key)) == target_norm:
            raise ValidationError(
                f'A document named "{name}" already exists in this folder (id={doc_key}).',
                {"document_id": doc_key},
            )


def tree_create_folder(state: TreeBatchState, item: TreeOperationInput, idx: TreeIndex, prefix: str) -> None:
    if not item.name:
        raise ValidationError(f"{prefix}create_folder requires name.")
    folder_name = validate_folder_name(item.name)
    parent_ref = item.parent or ""
    parent_id = resolve_folder(parent_ref, idx, allow_unfiled=False) if parent_ref else ""
    if parent_id:
        state.require_seen(
            parent_id, f'{prefix}Parent folder "{parent_ref}" has not been inspected. Call list_folder first.'
        )
    for sibling_id in idx.children.get(parent_id, ()):
        if sibling_id in idx.folders and idx.folders[sibling_id].name.casefold() == folder_name.casefold():
            raise ValidationError(f'{prefix}A folder named "{folder_name}" already exists in that parent folder.')
    state.folder_counter += 1
    temp_folder_id = f"new_folder:{state.folder_counter}"
    real_folder_id = f"fld_{uuid.uuid4().hex[:12]}"
    state.new_folders[temp_folder_id] = real_folder_id
    state.nodes.append(TreeNode(id=temp_folder_id, kind="folder", name=folder_name, parent_id=parent_id or None))
    state.created_folders.append((temp_folder_id, folder_name))
    state.ops.append(
        {
            "op": "create_folder",
            "temp_id": temp_folder_id,
            "folder_id": real_folder_id,
            "name": folder_name,
            "parent": state.new_folders.get(parent_id, parent_id) if parent_id else "",
        }
    )
    state.mark_affected(parent_id)
    state.mark_affected(temp_folder_id)


def _check_move_targets(
    resolved_items: list[tuple[str, Literal["folder", "file"]]],
    seen_in_move: set[str],
    dest_id: str,
    idx: TreeIndex,
    prefix: str,
    effective_name: Callable[[str], str],
) -> None:
    for node_id, kind in resolved_items:
        if kind == "folder":
            cursor = dest_id
            while cursor:
                if cursor == node_id:
                    raise ValidationError(f'{prefix}Cannot move folder "{node_id}" into itself or a child.')
                cursor = idx.parents.get(cursor, "")
    dest_folders = {
        idx.folders[c].name.casefold()
        for c in idx.children.get(dest_id, ())
        if c not in seen_in_move and c in idx.folders
    }
    dest_files = {
        normalize_name(effective_name(c))
        for c in idx.children.get(dest_id, ())
        if c not in seen_in_move and c not in idx.folders
    }
    for node_id, kind in resolved_items:
        if kind == "folder":
            fname = idx.folders[node_id].name.casefold()
            if fname in dest_folders:
                raise ValidationError(
                    f'{prefix}Destination already contains a folder named "{idx.folders[node_id].name}".'
                )
            dest_folders.add(fname)
        else:
            dname = effective_name(node_id)
            dnorm = normalize_name(dname)
            if dnorm in dest_files:
                raise ValidationError(f'{prefix}Destination already contains a document named "{dname}".')
            dest_files.add(dnorm)


def _resolve_move_items(
    state: TreeBatchState,
    items: Sequence[str],
    idx: TreeIndex,
    prefix: str,
    *,
    all_doc_keys: Sequence[str],
    creation_keys: Collection[str],
    existing_keys: Collection[str],
    effective_name: Callable[[str], str],
) -> tuple[list[tuple[str, Literal["folder", "file"]]], set[str]]:
    resolved_items: list[tuple[str, Literal["folder", "file"]]] = []
    seen_in_move: set[str] = set()
    for raw_item in items:
        node_id, kind = resolve_tree_item(
            raw_item,
            all_doc_keys=all_doc_keys,
            creation_keys=creation_keys,
            existing_keys=existing_keys,
            effective_name=effective_name,
            idx=idx,
        )
        if node_id in seen_in_move:
            raise ValidationError(f'{prefix}Duplicate item "{raw_item}" in move.')
        seen_in_move.add(node_id)
        state.require_seen(
            node_id,
            f'{prefix}Item "{raw_item}" has not been inspected in this reply. '
            "Call list_folder, find_documents, or search_text first.",
        )
        if node_id.startswith("new:"):
            state.depends_on.add(node_id)
        resolved_items.append((node_id, kind))
    return resolved_items, seen_in_move


def _resolve_before_anchor(
    before_ref: str | None,
    dest_id: str,
    seen_in_move: set[str],
    idx: TreeIndex,
    node_by_id: dict[str, TreeNode],
    prefix: str,
    *,
    all_doc_keys: Sequence[str],
    creation_keys: Collection[str],
    existing_keys: Collection[str],
    effective_name: Callable[[str], str],
) -> str | None:
    if not before_ref:
        return None
    b_id, _ = resolve_tree_item(
        before_ref,
        all_doc_keys=all_doc_keys,
        creation_keys=creation_keys,
        existing_keys=existing_keys,
        effective_name=effective_name,
        idx=idx,
    )
    if b_id in seen_in_move:
        raise ValidationError(f"{prefix}Cannot place an item before itself.")
    if idx.parents.get(b_id, "") != dest_id:
        raise ValidationError(f'{prefix}before target "{before_ref}" is not in the destination folder.')
    if b_id not in node_by_id:
        raise ValidationError(
            f'{prefix}before target "{before_ref}" is not filed in the destination folder. '
            "Move it into the folder first or omit before."
        )
    return b_id


def tree_move(
    state: TreeBatchState,
    item: TreeOperationInput,
    idx: TreeIndex,
    prefix: str,
    *,
    all_doc_keys: Sequence[str],
    creation_keys: Collection[str],
    existing_keys: Collection[str],
    effective_name: Callable[[str], str],
) -> None:
    if not item.items:
        raise ValidationError(f"{prefix}move requires a non-empty items list.")
    dest_ref = item.to or ""
    dest_id = resolve_folder(dest_ref, idx, allow_unfiled=False) if dest_ref else ""
    if dest_id:
        state.require_seen(
            dest_id, f'{prefix}Destination folder "{dest_ref}" has not been inspected. Call list_folder first.'
        )
    resolved_items, seen_in_move = _resolve_move_items(
        state,
        item.items,
        idx,
        prefix,
        all_doc_keys=all_doc_keys,
        creation_keys=creation_keys,
        existing_keys=existing_keys,
        effective_name=effective_name,
    )
    _check_move_targets(resolved_items, seen_in_move, dest_id, idx, prefix, effective_name)

    node_by_id = {n.id: n for n in state.nodes}
    before_id = _resolve_before_anchor(
        item.before,
        dest_id,
        seen_in_move,
        idx,
        node_by_id,
        prefix,
        all_doc_keys=all_doc_keys,
        creation_keys=creation_keys,
        existing_keys=existing_keys,
        effective_name=effective_name,
    )
    moved_nodes: list[TreeNode] = []
    for node_id, kind in resolved_items:
        old_parent = idx.parents.get(node_id, "")
        if old_parent != idx.unfiled:
            state.mark_affected(old_parent)
        existing_node = node_by_id.get(node_id)
        moved_nodes.append(
            replace(existing_node, parent_id=dest_id or None)
            if existing_node is not None
            else TreeNode(id=node_id, kind=kind, parent_id=dest_id or None)
        )
    state.nodes = [n for n in state.nodes if n.id not in seen_in_move]
    if before_id is not None:
        insert_at = next((i for i, n in enumerate(state.nodes) if n.id == before_id), None)
        if insert_at is None:
            raise ValidationError(
                f'{prefix}before target "{item.before}" is not filed in the destination folder. '
                "Move it into the folder first or omit before."
            )
        state.nodes[insert_at:insert_at] = moved_nodes
    else:
        state.nodes.extend(moved_nodes)
    state.ops.append(
        {
            "op": "move",
            "items": [state.new_folders.get(nid, nid) for nid, _ in resolved_items],
            "to": state.new_folders.get(dest_id, dest_id) if dest_id else "",
            "before": state.new_folders.get(before_id, before_id) if before_id else "",
        }
    )
    state.mark_affected(dest_id)


def tree_rename_folder(state: TreeBatchState, item: TreeOperationInput, idx: TreeIndex, prefix: str) -> None:
    if not item.folder or not item.name:
        raise ValidationError(f"{prefix}rename_folder requires folder and name.")
    folder_id = resolve_folder(item.folder, idx, allow_unfiled=False)
    if not folder_id:
        raise ValidationError(f"{prefix}Cannot rename the root folder.")
    state.require_seen(folder_id, f'{prefix}Folder "{item.folder}" has not been inspected. Call list_folder first.')
    new_name = validate_folder_name(item.name)
    parent_id = idx.parents.get(folder_id, "")
    for sibling_id in idx.children.get(parent_id, ()):
        if (
            sibling_id != folder_id
            and sibling_id in idx.folders
            and idx.folders[sibling_id].name.casefold() == new_name.casefold()
        ):
            raise ValidationError(f'{prefix}A folder named "{new_name}" already exists in that parent folder.')
    state.nodes = [replace(n, name=new_name) if n.id == folder_id else n for n in state.nodes]
    state.ops.append({"op": "rename_folder", "folder": state.new_folders.get(folder_id, folder_id), "name": new_name})
    state.mark_affected(parent_id)


def tree_delete_folder(state: TreeBatchState, item: TreeOperationInput, idx: TreeIndex, prefix: str) -> None:
    if not item.folder:
        raise ValidationError(f"{prefix}delete_folder requires folder.")
    folder_id = resolve_folder(item.folder, idx, allow_unfiled=False)
    if not folder_id:
        raise ValidationError(f"{prefix}Cannot delete the root folder.")
    state.require_seen(folder_id, f'{prefix}Folder "{item.folder}" has not been inspected. Call list_folder first.')
    remaining = idx.children.get(folder_id, ())
    if remaining:
        raise ValidationError(
            f'{prefix}Folder "{idx.folders[folder_id].name}" is not empty '
            f"({len(remaining)} item(s) inside). Move items out before deleting."
        )
    parent_id = idx.parents.get(folder_id, "")
    state.nodes = [n for n in state.nodes if n.id != folder_id]
    state.ops.append({"op": "delete_folder", "folder": state.new_folders.get(folder_id, folder_id)})
    state.mark_affected(parent_id)


def apply_tree_batch(
    state: TreeBatchState,
    operations: Sequence[TreeOperationInput],
    *,
    all_doc_keys: Sequence[str],
    creation_keys: Collection[str],
    existing_keys: Collection[str],
    effective_name: Callable[[str], str],
) -> None:
    for step, item in enumerate(operations, start=1):
        prefix = f"Tree op #{step}: " if len(operations) > 1 else ""
        idx = build_tree_index(state.nodes, all_doc_keys)
        if item.op == "create_folder":
            tree_create_folder(state, item, idx, prefix)
        elif item.op == "move":
            tree_move(
                state,
                item,
                idx,
                prefix,
                all_doc_keys=all_doc_keys,
                creation_keys=creation_keys,
                existing_keys=existing_keys,
                effective_name=effective_name,
            )
        elif item.op == "rename_folder":
            tree_rename_folder(state, item, idx, prefix)
        else:
            tree_delete_folder(state, item, idx, prefix)


def format_tree_echo(
    state: TreeBatchState,
    final_idx: TreeIndex,
    page_limit: int,
    *,
    document_card_for: Callable[[str, TreeIndex], dict[str, object]],
) -> str:
    summary: dict[str, object] = {
        "staged_tree_ops": len(state.ops),
        **(
            {"created_folders": [{"id": fid, "name": fname} for fid, fname in state.created_folders]}
            if state.created_folders
            else {}
        ),
    }
    folders_out: list[dict[str, object]] = []
    room = max(120, page_limit - len(compact(summary)) - 48)
    for fid in state.affected_folders:
        if fid and fid not in final_idx.folders:
            continue
        children_cards = [
            folder_card(c, final_idx) if c in final_idx.folders else {"kind": "file", **document_card_for(c, final_idx)}
            for c in final_idx.children.get(fid, ())[:20]
        ]
        entry: dict[str, object] = {
            "folder": final_idx.folder_paths.get(fid, "/") if fid else "/",
            "id": fid,
            "items": limited_items(children_cards, max(60, room // max(1, len(state.affected_folders)))),
        }
        if len(compact([*folders_out, entry])) <= room:
            folders_out.append(entry)
    summary["affected"] = folders_out
    text = compact(summary)
    return text if len(text) <= page_limit else compact(fit_metadata(summary, page_limit))


def discard_doc_from_tree_ops(tree_ops: Sequence[dict[str, JsonValue]], doc_key: str) -> list[dict[str, JsonValue]]:
    cleaned: list[dict[str, JsonValue]] = []
    for op in tree_ops:
        if op.get("op") == "move" and isinstance(op.get("items"), list):
            remaining = [x for x in op["items"] if x != doc_key]
            if remaining:
                cleaned.append({**op, "items": remaining})
        else:
            cleaned.append(op)
    return cleaned


__all__ = [
    "TreeBatchState",
    "TreeIndex",
    "TreeOperationInput",
    "apply_tree_batch",
    "build_tree_index",
    "check_unique_name_in_folder",
    "discard_doc_from_tree_ops",
    "doc_path",
    "folder_card",
    "folder_parts_of",
    "format_tree_echo",
    "resolve_document_key",
    "resolve_folder",
    "resolve_tree_item",
    "tree_create_folder",
    "tree_delete_folder",
    "tree_move",
    "tree_rename_folder",
    "validate_folder_name",
]
