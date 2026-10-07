"""整理：候选、冲突、捡回 / 收进世界、批注（30-contracts/01-rest-api.md §3 / §8）。作者专属。"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, Depends
from fireside_curation.domain.annotation import AnnotationRefs
from fireside_kernel.ids import ActId, AnnotationId, BranchId, CandidateId, ChannelId, ConflictId, EventId, FactId
from fireside_world.domain.model import Knowledge
from pydantic import BaseModel, Field

from fireside_server.container import Container
from fireside_server.deps import (
    View,
    annotation_service,
    author_view,
    curation_fact_service,
    curation_query_service,
    decision_service,
    get_container,
    read,
    write,
)
from fireside_server.dto import fact_dto, j
from fireside_server.routers.worlds import KnowledgeIn

if TYPE_CHECKING:
    from fireside_curation.application import (
        AnnotationService,
        CurationFactService,
        CurationQueryService,
        DecisionService,
    )

logger = logging.getLogger(__name__)
router = APIRouter(tags=["curation"])


class AdoptIn(BaseModel):
    layer: Literal["world", "channel"] | None = None
    knowledge: KnowledgeIn | None = None
    presentation: Literal["boxed", "gm_notes"] | None = None
    target_branch_id: BranchId | None = None


class ResolveIn(BaseModel):
    choice: Literal["keep_existing", "take_new", "both_as_claim", "both_hold"]


class PickIn(BaseModel):
    target_branch_id: BranchId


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
    resolved_act_id: ActId | None = None


def _k(k: KnowledgeIn | None) -> Knowledge | None:
    return k.to_knowledge() if k else None


@router.get("/acts/{act_id}/candidates", operation_id="curation_candidates")
async def list_candidates(
    act_id: ActId,
    status: str | None = None,
    c: Container = Depends(get_container),
    queries: CurationQueryService = Depends(curation_query_service),
    _: View = Depends(author_view),
) -> list[Any]:
    async with read(c):
        return j(await queries.list_candidates(act_id, status=status))


@router.post("/candidates/{candidate_id}/adopt", operation_id="curation_adopt")
async def adopt(
    candidate_id: CandidateId,
    body: AdoptIn,
    c: Container = Depends(get_container),
    decisions: DecisionService = Depends(decision_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        r = await decisions.adopt(
            candidate_id, layer=body.layer, knowledge=_k(body.knowledge), presentation=body.presentation
        )
    return {**j(r.candidate), "draft_act_id": r.draft_act_id, "draft_opened": r.draft_opened}


@router.post("/candidates/{candidate_id}/discard", operation_id="curation_discard")
async def discard(
    candidate_id: CandidateId,
    c: Container = Depends(get_container),
    decisions: DecisionService = Depends(decision_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        return j(await decisions.discard(candidate_id))


@router.get("/channels/{channel_id}/conflicts", operation_id="curation_conflicts")
async def list_conflicts(
    channel_id: ChannelId,
    status: str | None = "open",
    act: ActId | None = None,
    c: Container = Depends(get_container),
    queries: CurationQueryService = Depends(curation_query_service),
    _: View = Depends(author_view),
) -> list[dict[str, Any]]:
    async with read(c) as u:
        items = await queries.list_conflicts(channel_id, status=status, act_id=act)
        out = []
        for k in items:
            d = j(k)
            existing = await u.facts.get(k.existing_fact_id)
            cand = await u.candidates.get(k.candidate_id)
            d["existing_fact"] = fact_dto(existing) if existing else None
            d["candidate"] = j(cand)
            d["existing_born_depth"] = (
                (await u.acts.depth_of([existing.born_act_id])).get(existing.born_act_id)
                if existing and existing.born_act_id
                else None
            )
            out.append(d)
    return out


@router.post("/conflicts/{conflict_id}/resolve", operation_id="curation_resolve")
async def resolve(
    conflict_id: ConflictId,
    body: ResolveIn,
    c: Container = Depends(get_container),
    decisions: DecisionService = Depends(decision_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        r = await decisions.resolve(conflict_id, body.choice)
    return {
        "conflict": j(r.conflict),
        "candidate": j(r.candidate),
        "draft_act_id": r.draft_act_id,
        "draft_opened": r.draft_opened,
    }


@router.post("/facts/{fact_id}/pick", status_code=201, operation_id="facts_pick")
async def pick(
    fact_id: FactId,
    body: PickIn,
    c: Container = Depends(get_container),
    facts: CurationFactService = Depends(curation_fact_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        r = await facts.pick(fact_id, body.target_branch_id)
    return {**fact_dto(r.fact), "draft_act_id": r.draft_act_id, "draft_opened": r.draft_opened}


@router.post("/facts/{fact_id}/promote", status_code=201, operation_id="facts_promote")
async def promote(
    fact_id: FactId,
    body: PromoteIn,
    c: Container = Depends(get_container),
    facts: CurationFactService = Depends(curation_fact_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        f = await facts.promote(fact_id, knowledge=_k(body.knowledge), presentation=body.presentation)
    return fact_dto(f)


@router.get("/channels/{channel_id}/annotations", operation_id="curation_annotations")
async def list_annotations(
    channel_id: ChannelId,
    status: str | None = None,
    kind: str | None = None,
    c: Container = Depends(get_container),
    annotations: AnnotationService = Depends(annotation_service),
    _: View = Depends(author_view),
) -> list[Any]:
    async with read(c):
        return j(await annotations.list_annotations(channel_id, status=status, kind=kind))


@router.post("/acts/{act_id}/annotations", status_code=201, operation_id="curation_annotations_create")
async def create_annotation(
    act_id: ActId,
    body: AnnotationIn,
    c: Container = Depends(get_container),
    annotations: AnnotationService = Depends(annotation_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        return j(
            await annotations.create_annotation(
                act_id,
                kind=body.kind,
                text=body.text,
                refs=AnnotationRefs(
                    event_ids=tuple(EventId(value) for value in body.refs.get("event_ids", [])),
                    fact_ids=tuple(FactId(value) for value in body.refs.get("fact_ids", [])),
                ),
            )
        )


@router.patch("/annotations/{annotation_id}", operation_id="curation_annotations_update")
async def update_annotation(
    annotation_id: AnnotationId,
    body: AnnotationPatch,
    c: Container = Depends(get_container),
    annotations: AnnotationService = Depends(annotation_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        return j(
            await annotations.update_annotation(
                annotation_id, text=body.text, status=body.status, resolved_act_id=body.resolved_act_id
            )
        )
