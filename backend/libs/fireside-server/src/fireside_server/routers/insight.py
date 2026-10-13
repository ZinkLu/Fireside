"""洞察：提醒、对照（0 次模型调用）、诊断、死设定、折叠（30-contracts/01-rest-api.md §9）。"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.ids import ActId, BranchId, ChannelId, ReminderId, WorldId
from pydantic import BaseModel

from fireside_server.container import Container
from fireside_server.deps import (
    View,
    act_quote_service,
    act_service,
    author_view,
    compare_service,
    dead_facts_service,
    diagnostics_service,
    fold_service,
    get_container,
    read,
    reminder_service,
    timeline_service,
    write,
)
from fireside_server.dto import j

if TYPE_CHECKING:
    from fireside_insight.application import (
        CompareService,
        DeadFactsService,
        DiagnosticsService,
        FoldService,
        ReminderService,
    )
    from fireside_rehearsal.application import ActQuoteService, ActService
    from fireside_timeline.application import TimelineService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["insight"])


class FoldIn(BaseModel):
    branch_ids: list[BranchId]


@router.get("/acts/{act_id}/reminders", operation_id="insight_reminders")
async def reminders(
    act_id: ActId,
    timing: Literal["pre", "post"] | None = None,
    c: Container = Depends(get_container),
    reminders: ReminderService = Depends(reminder_service),
    _: View = Depends(author_view),
) -> list[Any]:
    async with read(c):
        return j(await reminders.list_reminders(act_id, timing))


@router.post("/reminders/{reminder_id}/dismiss", operation_id="insight_dismiss")
async def dismiss(
    reminder_id: ReminderId,
    c: Container = Depends(get_container),
    reminders: ReminderService = Depends(reminder_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        return j(await reminders.dismiss_reminder(reminder_id))


@router.post("/reminders/{reminder_id}/use", operation_id="insight_use")
async def use(
    reminder_id: ReminderId,
    c: Container = Depends(get_container),
    reminders: ReminderService = Depends(reminder_service),
    acts: ActService = Depends(act_service),
    quotes: ActQuoteService = Depends(act_quote_service),
    view: View = Depends(author_view),
) -> dict[str, Any]:
    """先 UseReminder，再把提醒文本附到方向（rehearsal.AppendDirectionHint）。"""
    async with write(c):
        r = await reminders.use_reminder(reminder_id)
        await acts.append_direction_hint(r.act_id, r.text)
    from fireside_server.routers.acts import _detail

    return await _detail(c, acts, quotes, r.act_id, view)


@router.get("/channels/{channel_id}/compare", operation_id="insight_compare")
async def compare(
    channel_id: ChannelId,
    a: BranchId | None = None,
    b: BranchId | None = None,
    c: Container = Depends(get_container),
    timeline: TimelineService = Depends(timeline_service),
    comparer: CompareService = Depends(compare_service),
    _: View = Depends(author_view),
) -> JSONResponse:
    async with read(c) as u:
        if a is None or b is None:
            t = await timeline.get_timeline(channel_id)
            branches = [x for x in await u.branches.by_channel(channel_id) if x.tip_act_id]
            a = a or t.canon_branch_id
            b = b or next((x.id for x in reversed(branches) if x.id != a), None)
        if a is None or b is None:
            raise ValidationError("需要两条故事线才能对比", {"channel_id": channel_id})
        cmp = await comparer.compare(channel_id, a, b, config=c.config.insight, cache=c.derived_cache)
    return JSONResponse(j(cmp))


@router.get("/channels/{channel_id}/diagnostics", operation_id="insight_diagnostics")
async def diagnostics(
    channel_id: ChannelId,
    branch: BranchId | None = None,
    c: Container = Depends(get_container),
    timeline: TimelineService = Depends(timeline_service),
    diag: DiagnosticsService = Depends(diagnostics_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with read(c):
        branch = branch or (await timeline.get_timeline(channel_id)).canon_branch_id
        if branch is None:
            raise NotFound("branch", channel_id)
        d = await diag.diagnostics(
            channel_id, branch, ooc_classifier=c.ooc_classifier, config=c.config.insight, cache=c.derived_cache
        )
    return j(d)


@router.get("/worlds/{world_id}/diagnostics/dead-facts", operation_id="insight_dead_facts")
async def dead_facts(
    world_id: WorldId,
    branch: BranchId,
    c: Container = Depends(get_container),
    dead: DeadFactsService = Depends(dead_facts_service),
    _: View = Depends(author_view),
) -> list[Any]:
    async with read(c):
        return j(await dead.dead_facts(world_id, branch, config=c.config.insight))


@router.post("/channels/{channel_id}/fold", status_code=202, operation_id="insight_fold")
async def fold(
    channel_id: ChannelId,
    body: FoldIn,
    c: Container = Depends(get_container),
    folder: FoldService = Depends(fold_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async def job() -> object:
        res = await folder.fold(
            channel_id,
            body.branch_ids,
            rewriter=c.modal_rewriter,
            config=c.config.insight,
            cache=c.derived_cache,
        )
        handle = c.runner.find_by_ref(f"fold:{channel_id}")
        if handle is not None:
            handle.result = res
            handle.result_ref = f"fold:{channel_id}"
        return res

    h = c.runner.submit("fold", job, ref_type="fold", ref_id=f"fold:{channel_id}")
    return {"task_id": h.task_id}


__all__ = ["Response", "router"]
