"""健康、诊断、示例、通用任务（30-contracts/01-rest-api.md §1）。"""

from __future__ import annotations

import logging
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from fireside_kernel.errors import NotFound

from fireside_server.composition import install_sample
from fireside_server.deps import View, author_view, get_container, read

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])
VERSION = "0.2.0"


@router.get("/health", operation_id="health_get")
def health() -> dict[str, Any]:
    return {"status": "ok", "version": VERSION}


@router.get("/doctor", operation_id="health_doctor")
def doctor(c=Depends(get_container), _: View = Depends(author_view)) -> dict[str, Any]:
    from fireside_server.doctor import run_checks

    return {"checks": [asdict(x) for x in run_checks(c)]}


@router.get("/samples", operation_id="health_samples")
def list_samples(c=Depends(get_container)) -> list[dict[str, Any]]:
    import fireside_samples as samples

    with read(c) as u:
        installed = u.sample_installs.installed_names()
    out = []
    for m in samples.list_samples():
        detail = None
        try:
            problems = samples.validate(samples.load(m.name))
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
def install(name: str, fresh: bool = False, c=Depends(get_container), _: View = Depends(author_view)) -> JSONResponse:
    ids, created = install_sample(c, name, fresh=fresh)
    return JSONResponse(ids, status_code=201 if created else 200)


def _task_resource(c: Any, task_id: str) -> dict[str, Any]:
    h = c.runner.get(task_id)
    if h is not None:
        return h.to_resource()
    with read(c) as u:
        t = u.advance_tasks.get(task_id)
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
def get_task(task_id: str, c=Depends(get_container), _: View = Depends(author_view)) -> dict[str, Any]:
    return _task_resource(c, task_id)


@router.post("/tasks/{task_id}/cancel", operation_id="acts_task_cancel")
def cancel_task(task_id: str, c=Depends(get_container), _: View = Depends(author_view)) -> dict[str, Any]:
    h = c.runner.cancel(task_id)
    if h is None:
        c.coordinator.cancel(f"advance:{task_id}")
    return _task_resource(c, task_id)
