"""Compose the bounded progressive brief and seed the read ledger."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import islice

from fireside_authoring.service.tools import change_card
from fireside_authoring.workspace import ReadLedger, WorkspaceView, clip, compact, limited_items, outline, selection
from fireside_models.authoring import AuthoringMessage, AuthoringMode, AuthoringTarget, Citation, Snapshot
from fireside_models.llm import Message
from fireside_models.rule import RuleDocumentSchema


@dataclass(frozen=True)
class ModelContext:
    prompt: str
    history: tuple[Message, ...] = ()


def _head(snapshot: Snapshot, limit: int) -> Citation:
    return Citation(
        kind="module" if snapshot.module else "world",
        id=snapshot.module.id if snapshot.module else snapshot.world.id,
        label=snapshot.name,
        excerpt=snapshot.description[:limit],
    )


def _type_table(schema: RuleDocumentSchema) -> tuple[dict[str, list[str]], bool]:
    table: dict[str, list[str]] = {}
    truncated = False
    for spec in schema.doc_types:
        keys = limited_items((p.key for p in spec.properties[:32]), 800)
        if len(compact({**table, spec.key: keys})) > 3500:
            return table, True
        table[spec.key] = keys
        truncated |= len(keys) < len(spec.properties)
    return table, truncated


def progressive_context(
    view: WorkspaceView,
    ledger: ReadLedger,
    target: AuthoringTarget,
    prompt: str,
    mode: AuthoringMode,
    sources: tuple[Citation, ...],
    history: tuple[AuthoringMessage, ...],
    schema: RuleDocumentSchema,
) -> ModelContext:
    """Build a fixed-size progressive brief independent of world size.

    Session replies and standalone generate() calls both include workspace-scoped recent_proposals, so the
    assistant stays aware of recent pending or resolved proposals in the same world or module.
    """
    snapshot = view.snapshot
    workspace = _head(snapshot, 1500)
    ledger.record(workspace)
    types, truncated = _type_table(schema)
    root_folders = (view.folder_card(key) for key in view.children.get("", []) if key in view.folders)
    top_folders = limited_items(islice(root_folders, 40), 3500)
    ledger.mark_seen(*(item["id"] for item in top_folders if isinstance(item.get("id"), str)))
    brief: dict[str, object] = {
        "mode": mode,
        "prompt": prompt,
        "workspace": {
            "kind": workspace.kind,
            "id": workspace.id,
            "name": clip(workspace.label, 160),
            "description": workspace.excerpt,
            "description_truncated": len(snapshot.description) > 1500,
            "stats": {"documents": len(view.entities), "folders": len(view.folders) - int(view.unfiled is not None)},
            "top_folders": top_folders,
            "document_types": types,
            "document_types_truncated": truncated,
        },
    }
    if target.entity_id is not None:
        entity = view.entities[target.entity_id]
        ledger.mark_seen(entity.id)
        card = view.card(entity)
        card["summary"] = clip(entity.summary, 300)
        card["outline"] = limited_items(outline(entity), 3000)
        if target.selected_text:
            card["selection"] = selection(entity.body_markdown, target.selected_text)
        brief["target"] = card
    elif target.selected_text:
        brief["selection"] = {"text": target.selected_text[:2000]}
    if sources:
        web = tuple(c.model_copy(update={"excerpt": c.excerpt[:600], "label": clip(c.label, 160)}) for c in sources[:5])
        results = limited_items((c.model_dump(exclude_none=True) for c in web), 5000)
        brief["web_results"] = results
        for citation in web[: len(results)]:
            ledger.record(citation)
    brief["recent_proposals"] = limited_items(
        (
            {
                "id": p.id,
                "status": p.status,
                "summary": clip(p.summary, 300),
                "operation_count": len(p.operations),
                "changes": limited_items((change_card(op) for op in p.operations), 700),
            }
            for p in reversed(view.recent_proposals)
        ),
        4500,
    )
    turns = history[-12:]
    consulted = dict.fromkeys(clip(c.label, 120) for m in reversed(turns) for c in m.citations if c.kind == "entity")
    brief["consulted"] = limited_items(islice(consulted, 20), 1500)
    if mode == "edit":
        brief["editing"] = {
            "staging": True,
            "limits": {"tool_calls": 40, "write_calls": 30, "documents": 30, "created": 10},
        }
    return ModelContext(compact(brief), tuple(Message(role=m.role, content=m.content[:4000]) for m in turns))
