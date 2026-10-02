"""整理：候选、冲突、捡回 / 收进世界、批注（30-contracts/01-rest-api.md §3 / §8）。作者专属。"""

from __future__ import annotations

import logging
from typing import Any, Literal

import fireside_curation as cur
from fastapi import APIRouter, Depends
from fireside_world.domain.model import Knowledge
from pydantic import BaseModel, Field

from fireside_server.deps import View, author_view, get_container, read, write
from fireside_server.dto import fact_dto, j
from fireside_server.routers.worlds import KnowledgeIn

logger = logging.getLogger(__name__)
router = APIRouter(tags=["curation"])


class AdoptIn(BaseModel):
    layer: Literal["world", "channel"] | None = None
    knowledge: KnowledgeIn | None = None
    presentation: Literal["boxed", "gm_notes"] | None = None
    target_branch_id: str | None = None


class ResolveIn(BaseModel):
    choice: Literal["keep_existing", "take_new", "both_as_claim", "both_hold"]


class PickIn(BaseModel):
    target_branch_id: str


class PromoteIn(BaseModel):
    knowledge: KnowledgeIn | None = None
    presentation: Literal["boxed", "gm_notes"] | None = None


class AnnotationIn(BaseModel):
    kind: Literal["thread", "note"] = "thread"
    text: str
    refs: dict[str, list[str]] = Field(default_factory=dict)


class AnnotationPatch(BaseModel):
    text: str | None = None
    status: Literal["open", "resolved"] | None = None
    resolved_act_id: str | None = None


def _k(k: KnowledgeIn | None) -> Knowledge | None:
    return k.to_knowledge() if k else None


@router.get("/acts/{act_id}/candidates", operation_id="curation_candidates")
def list_candidates(
    act_id: str, status: str | None = None, c=Depends(get_container), _: View = Depends(author_view)
) -> list[Any]:
    with read(c) as u:
        return j(cur.list_candidates(u, act_id, status=status))


@router.post("/candidates/{candidate_id}/adopt", operation_id="curation_adopt")
def adopt(candidate_id: str, body: AdoptIn, c=Depends(get_container), _: View = Depends(author_view)) -> dict[str, Any]:
    with write(c) as u:
        r = cur.adopt(u, candidate_id, layer=body.layer, knowledge=_k(body.knowledge), presentation=body.presentation)
    return {**j(r.candidate), "draft_act_id": r.draft_act_id, "draft_opened": r.draft_opened}


@router.post("/candidates/{candidate_id}/discard", operation_id="curation_discard")
def discard(candidate_id: str, c=Depends(get_container), _: View = Depends(author_view)) -> Any:
    with write(c) as u:
        return j(cur.discard(u, candidate_id))


@router.get("/channels/{channel_id}/conflicts", operation_id="curation_conflicts")
def list_conflicts(
    channel_id: str,
    status: str | None = "open",
    act: str | None = None,
    c=Depends(get_container),
    _: View = Depends(author_view),
) -> list[dict[str, Any]]:
    with read(c) as u:
        items = cur.list_conflicts(u, channel_id, status=status, act_id=act)
        out = []
        for k in items:
            d = j(k)
            existing = u.facts.get(k.existing_fact_id)
            cand = u.candidates.get(k.candidate_id)
            d["existing_fact"] = fact_dto(existing) if existing else None
            d["candidate"] = j(cand)
            d["existing_born_depth"] = (
                u.acts.depth_of([existing.born_act_id]).get(existing.born_act_id)
                if existing and existing.born_act_id
                else None
            )
            out.append(d)
    return out


@router.post("/conflicts/{conflict_id}/resolve", operation_id="curation_resolve")
def resolve(
    conflict_id: str, body: ResolveIn, c=Depends(get_container), _: View = Depends(author_view)
) -> dict[str, Any]:
    with write(c) as u:
        r = cur.resolve(u, conflict_id, body.choice)
    return {
        "conflict": j(r.conflict),
        "candidate": j(r.candidate),
        "draft_act_id": r.draft_act_id,
        "draft_opened": r.draft_opened,
    }


@router.post("/facts/{fact_id}/pick", status_code=201, operation_id="facts_pick")
def pick(fact_id: str, body: PickIn, c=Depends(get_container), _: View = Depends(author_view)) -> dict[str, Any]:
    with write(c) as u:
        r = cur.pick(u, fact_id, body.target_branch_id)
    return {**fact_dto(r.fact), "draft_act_id": r.draft_act_id, "draft_opened": r.draft_opened}


@router.post("/facts/{fact_id}/promote", status_code=201, operation_id="facts_promote")
def promote(fact_id: str, body: PromoteIn, c=Depends(get_container), _: View = Depends(author_view)) -> dict[str, Any]:
    with write(c) as u:
        f = cur.promote(u, fact_id, knowledge=_k(body.knowledge), presentation=body.presentation)
    return fact_dto(f)


@router.get("/channels/{channel_id}/annotations", operation_id="curation_annotations")
def list_annotations(
    channel_id: str,
    status: str | None = None,
    kind: str | None = None,
    c=Depends(get_container),
    _: View = Depends(author_view),
) -> list[Any]:
    with read(c) as u:
        return j(cur.list_annotations(u, channel_id, status=status, kind=kind))


@router.post("/acts/{act_id}/annotations", status_code=201, operation_id="curation_annotations_create")
def create_annotation(act_id: str, body: AnnotationIn, c=Depends(get_container), _: View = Depends(author_view)) -> Any:
    with write(c) as u:
        return j(
            cur.create_annotation(
                u,
                act_id,
                kind=body.kind,
                text=body.text,
                refs=cur.AnnotationRefs(
                    event_ids=tuple(body.refs.get("event_ids", [])), fact_ids=tuple(body.refs.get("fact_ids", []))
                ),
            )
        )


@router.patch("/annotations/{annotation_id}", operation_id="curation_annotations_update")
def update_annotation(
    annotation_id: str, body: AnnotationPatch, c=Depends(get_container), _: View = Depends(author_view)
) -> Any:
    with write(c) as u:
        return j(
            cur.update_annotation(
                u, annotation_id, text=body.text, status=body.status, resolved_act_id=body.resolved_act_id
            )
        )
