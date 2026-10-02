"""洞察：提醒、对照（0 次模型调用）、诊断、死设定、折叠（30-contracts/01-rest-api.md §9）。"""

from __future__ import annotations

import logging
from typing import Any

import fireside_insight as ins
from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from fireside_rehearsal.application import acts as acts_uc
from fireside_timeline.application import service as tl
from pydantic import BaseModel

from fireside_server.deps import View, author_view, get_container, read, write
from fireside_server.dto import j

logger = logging.getLogger(__name__)
router = APIRouter(tags=["insight"])


class FoldIn(BaseModel):
    branch_ids: list[str]


@router.get("/acts/{act_id}/reminders", operation_id="insight_reminders")
def reminders(
    act_id: str, timing: str | None = None, c=Depends(get_container), _: View = Depends(author_view)
) -> list[Any]:
    with read(c) as u:
        return j(ins.list_reminders(u, act_id, timing))


@router.post("/reminders/{reminder_id}/dismiss", operation_id="insight_dismiss")
def dismiss(reminder_id: str, c=Depends(get_container), _: View = Depends(author_view)) -> Any:
    with write(c) as u:
        return j(ins.dismiss_reminder(u, reminder_id))


@router.post("/reminders/{reminder_id}/use", operation_id="insight_use")
def use(reminder_id: str, c=Depends(get_container), view: View = Depends(author_view)) -> Any:
    """先 UseReminder，再把提醒文本附到方向（rehearsal.AppendDirectionHint）。"""
    with write(c) as u:
        r = ins.use_reminder(u, reminder_id)
        acts_uc.append_direction_hint(u, r.act_id, r.text)
    from fireside_server.routers.acts import _detail

    return _detail(c, r.act_id, view)


@router.get("/channels/{channel_id}/compare", operation_id="insight_compare")
def compare(
    channel_id: str,
    a: str | None = None,
    b: str | None = None,
    c=Depends(get_container),
    _: View = Depends(author_view),
) -> JSONResponse:
    with read(c) as u:
        if a is None or b is None:
            t = tl.get_timeline(u, channel_id)
            branches = [x for x in u.branches.by_channel(channel_id) if x.tip_act_id]
            a = a or t.canon_branch_id
            b = b or next((x.id for x in reversed(branches) if x.id != a), None)
        cmp = ins.compare(u, channel_id, a, b, config=c.config.insight, cache=c.derived_cache)
    return JSONResponse(j(cmp))


@router.get("/channels/{channel_id}/diagnostics", operation_id="insight_diagnostics")
def diagnostics(
    channel_id: str, branch: str | None = None, c=Depends(get_container), _: View = Depends(author_view)
) -> Any:
    with read(c) as u:
        branch = branch or tl.get_timeline(u, channel_id).canon_branch_id
        d = ins.diagnostics(
            u, channel_id, branch, ooc_classifier=c.ooc_classifier, config=c.config.insight, cache=c.derived_cache
        )
    return j(d)


@router.get("/worlds/{world_id}/diagnostics/dead-facts", operation_id="insight_dead_facts")
def dead_facts(world_id: str, branch: str, c=Depends(get_container), _: View = Depends(author_view)) -> list[Any]:
    with read(c) as u:
        return j(ins.dead_facts(u, world_id, branch, config=c.config.insight))


@router.post("/channels/{channel_id}/fold", status_code=202, operation_id="insight_fold")
def fold(channel_id: str, body: FoldIn, c=Depends(get_container), _: View = Depends(author_view)) -> dict[str, Any]:
    def job() -> Any:
        with c.uow(readonly=True) as u:
            res = ins.fold(
                u,
                channel_id,
                body.branch_ids,
                rewriter=c.modal_rewriter,
                config=c.config.insight,
                cache=c.derived_cache,
            )
        handle = c.runner.find_by_ref(f"fold:{channel_id}")
        if handle is not None:
            handle.progress = {"result": j(res)}
            handle.result_ref = f"fold:{channel_id}"
        return res

    h = c.runner.submit("fold", job, ref_type="fold", ref_id=f"fold:{channel_id}")
    return {"task_id": h.task_id}


__all__ = ["Response", "router"]
