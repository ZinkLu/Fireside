"""Compose a bounded progressive brief (default) or a static fallback request and seed the read ledger."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from itertools import islice

from fireside_kernel.errors import ValidationError
from fireside_llm import Message
from fireside_world.domain.doc_schemas import RuleDocumentSchema
from pydantic import TypeAdapter

from fireside_authoring.application.tools import change_card
from fireside_authoring.application.workspace import (
    ReadLedger,
    ReadRange,
    WorkspaceView,
    clip,
    compact,
    legacy_excerpt,
    limited_items,
    outline,
    selection,
)
from fireside_authoring.domain.model import (
    EXCERPT_TRUNCATED,
    AuthoringMessage,
    AuthoringMode,
    AuthoringTarget,
    Citation,
    GenerationRequest,
    Proposal,
    Snapshot,
)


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
    """Build a fixed-size progressive brief independent of world size and max_context_chars.

    Note: unlike static standalone generate(), progressive mode intentionally includes workspace-scoped
    recent_proposals for both session replies and standalone generate() calls so the assistant stays aware
    of recent pending or resolved proposals in the same world or module.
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
    return ModelContext(compact(brief), tuple(Message(m.role, m.content[:4000]) for m in turns))


# ---------------------------------------------------------------------------
# Static fallback context (used ONLY for context_strategy="static" or
# supports_tools=False fallback; never invoked by the progressive path).
# ---------------------------------------------------------------------------


def _citations(snapshot: Snapshot) -> tuple[Citation, ...]:
    """Static fallback only: materialize legacy excerpt citations for prefilled context."""
    return tuple(
        Citation(kind="entity", id=entity.id, label=entity.name, excerpt=legacy_excerpt(entity))
        for entity in snapshot.entities
    )


def _fit_file_tree(request: GenerationRequest, limit: int) -> GenerationRequest:
    """Static fallback only: keep the full directory when it fits, then prefer folders and the target file."""
    if not request.file_tree or len(request.model_dump_json(exclude_defaults=True)) <= limit:
        return request
    outline = tuple(node for node in request.file_tree if node.kind == "folder" or node.id == request.target.entity_id)
    request = request.model_copy(update={"file_tree": outline, "file_tree_truncated": True})
    if len(request.model_dump_json(exclude_defaults=True)) > limit:
        request = request.model_copy(update={"file_tree": ()})
    return request


def _fit_citation(citation: Citation, budget: int) -> Citation | None:
    """Static fallback only: clip one prefilled excerpt to fit within the remaining static budget."""
    overhead = len(citation.model_copy(update={"excerpt": ""}).model_dump_json())
    limit = min(12000, budget - overhead)
    while limit >= 0:
        excerpt = citation.excerpt
        if len(excerpt) > limit:
            if limit <= len(EXCERPT_TRUNCATED):
                return None
            excerpt = excerpt[: limit - len(EXCERPT_TRUNCATED)] + EXCERPT_TRUNCATED
        clipped = citation.model_copy(update={"excerpt": excerpt})
        if len(clipped.model_dump_json()) <= budget:
            return clipped
        # JSON escaping can make the excerpt longer on the wire.
        limit = len(excerpt) // 2
    return None


def _context(
    snapshot: Snapshot,
    request: GenerationRequest,
    documents: tuple[Citation, ...],
    sources: tuple[Citation, ...],
    budget: int,
) -> tuple[Citation, ...]:
    """Static fallback only: fill the remaining static budget with the selected document and relevant excerpts."""
    query = request.prompt + request.target.selected_text
    entity_id = request.target.entity_id
    tokens = set(re.findall(r"[\w]+", query.lower()))
    tokens.update(query[i : i + 2] for i in range(max(0, len(query) - 1)) if query[i : i + 2].strip())

    def relevance(citation: Citation) -> int:
        text = (citation.label + citation.excerpt).lower()
        return sum(token in text for token in tokens)

    head = _head(snapshot, max(0, min(12000, budget // 4)))
    selected = (c for c in documents if c.id == entity_id)
    others = sorted((c for c in documents if c.id != entity_id), key=relevance, reverse=True)
    result: list[Citation] = []
    for citation in (head, *selected, *sources, *others):
        if citation in request.sources:
            # The full edit target was budgeted before the directory, history and excerpts.
            result.append(citation)
        elif clipped := _fit_citation(citation, budget - 40):
            result.append(clipped)
            budget -= len(clipped.model_dump_json()) + 40
    return tuple(result)


def static_context(
    snapshot: Snapshot,
    ledger: ReadLedger,
    target: AuthoringTarget,
    prompt: str,
    mode: AuthoringMode,
    sources: tuple[Citation, ...],
    history: tuple[AuthoringMessage, ...],
    proposals: tuple[Proposal, ...],
    schema: RuleDocumentSchema,
    prompt_limit: int,
    max_history_messages: int,
) -> ModelContext:
    """Build a static-fallback GenerationRequest bounded by max_context_chars (via prompt_limit)."""
    documents = _citations(snapshot)
    request = GenerationRequest(
        target=target,
        mode=mode,
        prompt=prompt,
        sources=tuple(c for c in documents if c.id == target.entity_id) if mode == "edit" else (),
        document_types={s.key: tuple(p.key for p in s.properties) for s in schema.doc_types},
        file_tree=snapshot.world.file_tree,
    )
    # Leave room for sources and recent turns when choosing how much of the directory to send.
    request = _fit_file_tree(request, prompt_limit - 1000)
    budget = prompt_limit - len(request.model_dump_json(exclude_defaults=True))
    if budget < 0:
        if request.sources:
            raise ValidationError("The document exceeds the available authoring context")
        raise ValidationError("The request exceeds the authoring context budget")
    history_messages: list[Message] = []
    history_budget = budget // 4
    for item in reversed(history[-max_history_messages:]):
        message = Message(role=item.role, content=item.content[:8000])
        size = len(json.dumps(asdict(message), ensure_ascii=False))
        if size > history_budget:
            break
        history_messages.insert(0, message)
        history_budget -= size
    state = TypeAdapter(tuple[Proposal, ...]).dump_json(proposals[-5:]).decode() if proposals else ""
    state = state[: budget // 4]
    request = request.model_copy(update={"history": tuple(history_messages), "proposal_history": state})
    citations = _context(
        snapshot, request, documents, sources, prompt_limit - len(request.model_dump_json(exclude_defaults=True))
    )
    request = request.model_copy(update={"sources": citations})
    for citation in citations:
        text = citation.excerpt.removesuffix(EXCERPT_TRUNCATED)
        if citation.kind == "entity" and "\nBody:\n" in text:
            body = text.partition("\nBody:\n")[2]
            if body:
                ledger.record(
                    citation.model_copy(update={"excerpt": body}),
                    ReadRange(1, 0, body.count("\n") + 1, len(body.rsplit("\n", 1)[-1])),
                )
                continue
        ledger.record(citation.model_copy(update={"excerpt": text}))
    return ModelContext(request.model_dump_json(exclude_defaults=True))
