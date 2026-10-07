"""版本线（30-contracts/01-rest-api.md §5）。全部作者专属（角色视图 403）。"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, Depends
from fireside_kernel.ids import ActId, BranchId, ChannelId
from pydantic import BaseModel

from fireside_server.composition import RepoParallelLimit
from fireside_server.container import Container
from fireside_server.deps import View, act_service, author_view, get_container, read, timeline_service, write
from fireside_server.dto import j

if TYPE_CHECKING:
    from fireside_rehearsal.application import ActService
    from fireside_timeline.application import TimelineService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["timeline"])


class BranchIn(BaseModel):
    from_act_id: ActId
    name: str | None = None


class BranchPatch(BaseModel):
    name: str | None = None
    status: Literal["active", "abandoned"] | None = None


class CanonIn(BaseModel):
    branch_id: BranchId


class RedraftIn(BaseModel):
    name: str | None = None


@router.get("/channels/{channel_id}/timeline", operation_id="timeline_get")
async def timeline(
    channel_id: ChannelId,
    c: Container = Depends(get_container),
    timelines: TimelineService = Depends(timeline_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with read(c) as u:
        st = await timelines.timeline_structure(channel_id)
        records = await u.act_records.by_ids([a.id for a in st.acts])
        drafts = {b.draft_act_id for b in st.branches if b.draft_act_id}
        acts = []
        for a in st.acts:
            rec = records.get(a.id)
            acts.append(
                {
                    **j(a),
                    "is_key_act": bool(rec and rec.is_key_act),
                    "usage": j(rec.usage) if rec else None,
                    "has_draft": a.id in drafts,
                    "direction": rec.direction.text if rec and rec.direction else None,
                }
            )
        branches = []
        for b in st.branches:
            kind = "canon" if b.id == st.canon_branch_id else ("aside" if b.status == "abandoned" else "parallel")
            branches.append({**j(b), "line_kind": kind})
    return {
        "channel_id": channel_id,
        "canon_branch_id": st.canon_branch_id,
        "root_act_id": st.root_act_id,
        "roots": st.roots,
        "branches": branches,
        "acts": acts,
    }


@router.post("/channels/{channel_id}/branches", status_code=201, operation_id="timeline_branch")
async def create_branch(
    channel_id: ChannelId,
    body: BranchIn,
    force: bool = False,
    c: Container = Depends(get_container),
    timelines: TimelineService = Depends(timeline_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c) as u:
        b = await timelines.branch_from(
            body.from_act_id,
            name=body.name,
            force=force,
            policy=RepoParallelLimit(u.channels, c.config.policy.parallel_limit),
        )
    return j(b)


@router.patch("/branches/{branch_id}", operation_id="timeline_branch_update")
async def update_branch(
    branch_id: BranchId,
    body: BranchPatch,
    force: bool = False,
    c: Container = Depends(get_container),
    timelines: TimelineService = Depends(timeline_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c) as u:
        b = await timelines.update_branch(
            branch_id,
            name=body.name,
            status=body.status,
            force=force,
            policy=RepoParallelLimit(u.channels, c.config.policy.parallel_limit),
        )
    return j(b)


@router.get("/branches/{branch_id}/lineage", operation_id="timeline_lineage")
async def lineage(
    branch_id: BranchId,
    c: Container = Depends(get_container),
    timelines: TimelineService = Depends(timeline_service),
    _: View = Depends(author_view),
) -> list[dict[str, Any]]:
    async with read(c):
        return [j(a) for a in await timelines.branch_lineage(branch_id)]


@router.put("/channels/{channel_id}/canon", operation_id="timeline_canon")
async def set_canon(
    channel_id: ChannelId,
    body: CanonIn,
    c: Container = Depends(get_container),
    timelines: TimelineService = Depends(timeline_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        return j(await timelines.set_canon(channel_id, body.branch_id))


@router.post("/acts/{act_id}/redraft", status_code=201, operation_id="timeline_redraft")
async def redraft(
    act_id: ActId,
    body: RedraftIn,
    force: bool = False,
    c: Container = Depends(get_container),
    acts: ActService = Depends(act_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c) as u:
        b, draft, rec = await acts.redraft(
            act_id, name=body.name, force=force, policy=RepoParallelLimit(u.channels, c.config.policy.parallel_limit)
        )
    return {"branch": j(b), "draft_act": j(draft), "record": j(rec)}
