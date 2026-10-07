"""健康、诊断、示例、通用任务（30-contracts/01-rest-api.md §1）。"""

from __future__ import annotations

import logging
from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from fireside_kernel.errors import NotFound
from fireside_kernel.ids import TaskId

from fireside_server.container import Container
from fireside_server.deps import View, author_view, composition_service, get_container, read
from fireside_server.dto import task_resource

if TYPE_CHECKING:
    from fireside_server.composition import CompositionService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])
VERSION = "0.2.0"


@router.get("/health", operation_id="health_get")
async def health() -> dict[str, Any]:
    return {"status": "ok", "version": VERSION}


@router.get("/doctor", operation_id="health_doctor")
async def doctor(c: Container = Depends(get_container), _: View = Depends(author_view)) -> dict[str, Any]:
    from fireside_server.doctor import run_checks

    return {"checks": [asdict(x) for x in await run_checks(c)]}


@router.get("/samples", operation_id="health_samples")
async def list_samples(c: Container = Depends(get_container)) -> list[dict[str, Any]]:
    import fireside_samples as samples

    async with read(c) as u:
        installed = await u.sample_installs.installed_names()
    out = []
    for m in await samples.list_samples():
        detail = None
        try:
            problems = samples.validate(await samples.load(m.name))
            detail = "; ".join(problems[:3]) if problems else None
        except Exception as exc:  # noqa: BLE001 - 示例文件损坏仍列出
            detail = f"invalid: {exc}"
        out.append(
            {
                "name": m.name,
                "title": m.title,
                "description": m.description,
                "installed": m.name in installed,
                "detail": detail,
            }
        )
    return out


@router.post("/samples/{name}/install", operation_id="health_install")
async def install(
    name: str,
    fresh: bool = False,
    composition: CompositionService = Depends(composition_service),
    _: View = Depends(author_view),
) -> JSONResponse:
    ids, created = await composition.install_sample(name, fresh=fresh)
    return JSONResponse(asdict(ids), status_code=201 if created else 200)


async def _task_resource(c: Container, task_id: TaskId) -> dict[str, Any]:
    h = c.runner.get(task_id)
    if h is not None:
        return task_resource(h)
    async with read(c) as u:
        t = await u.advance_tasks.get(task_id)
    if t is None:
        raise NotFound("task", task_id)
    from fireside_server.dto import j

    return {
        "id": t.id,
        "task_id": t.id,
        "kind": "advance",
        "status": t.status,
        "ref": {"type": "branch", "id": t.branch_id},
        "progress": {
            "acts_done": t.acts_done,
            "acts_requested": t.acts_requested,
            "spent_usd_micros": t.spent_usd_micros,
            "current_act_id": t.current_act_id,
        },
        "result_ref": None,
        "error": j(t.error),
    }


@router.get("/tasks/{task_id}", operation_id="acts_task_get")
async def get_task(
    task_id: TaskId, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> dict[str, Any]:
    return await _task_resource(c, task_id)


@router.post("/tasks/{task_id}/cancel", operation_id="acts_task_cancel")
async def cancel_task(
    task_id: TaskId, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> dict[str, Any]:
    h = c.runner.cancel(task_id)
    if h is None:
        (await c.coordinator()).cancel_advance(task_id)
    return await _task_resource(c, task_id)
