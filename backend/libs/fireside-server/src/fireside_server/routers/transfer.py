"""导出 / 导入（30-contracts/01-rest-api.md §10）。"""

from __future__ import annotations

import logging
from typing import Any, Literal

import fireside_export as exp
import fireside_import as imp
from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fireside_export.schema import ExchangeSchemaValidator
from fireside_kernel.errors import ErrorCode, PreconditionFailed
from pydantic import BaseModel, Field

from fireside_server.deps import View, author_view, get_container, read, write
from fireside_server.dto import j

logger = logging.getLogger(__name__)
router = APIRouter(tags=["transfer"])


class ExportIn(BaseModel):
    kind: Literal["module", "script"]
    world_id: str | None = None
    branch_id: str | None = None
    format: Literal["json", "bundle", "markdown", "html", "pdf", "foundry"] = "json"
    options: dict[str, Any] = Field(default_factory=dict)


class ItemsIn(BaseModel):
    item_ids: list[str] | None = None
    all: bool = False


def _submit_render(c: Any, job_id: str) -> None:
    prose = exp.LlmProseGateway(c.gateway)
    c.runner.submit(
        "export",
        lambda: exp.render_export(c.uow, c.artifacts, job_id, registry=c.renderers, prose=prose),
        ref_type="export",
        ref_id=job_id,
    )


@router.post("/exports", operation_id="transfer_export")
def create_export(body: ExportIn, c=Depends(get_container), _: View = Depends(author_view)) -> JSONResponse:
    options = exp.ExportOptions(**body.options) if body.options else exp.ExportOptions()
    target = {"world_id": body.world_id} if body.kind == "module" else {"branch_id": body.branch_id}
    with write(c) as u:
        job = exp.create_export(
            u, c.artifacts, kind=body.kind, target=target, format=body.format, options=options, registry=c.renderers
        )
    if job.status == "queued":
        _submit_render(c, job.id)
        return JSONResponse(j(job), status_code=202)
    return JSONResponse(j(job), status_code=201)


@router.get("/exports/{export_id}", operation_id="transfer_export_get")
def get_export(export_id: str, c=Depends(get_container), _: View = Depends(author_view)) -> Any:
    with read(c) as u:
        return j(exp.get_export(u, export_id))


@router.get("/exports/{export_id}/download", operation_id="transfer_download")
def download(export_id: str, c=Depends(get_container), _: View = Depends(author_view)) -> StreamingResponse:
    with read(c) as u:
        d = exp.open_download(u, c.artifacts, export_id)
    return StreamingResponse(
        d.stream,
        media_type=d.mime,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{_q(d.filename)}",
            "Content-Length": str(d.size_bytes),
        },
    )


def _q(name: str) -> str:
    from urllib.parse import quote

    return quote(name)


@router.get("/exports/{export_id}/preview", operation_id="transfer_preview", response_class=HTMLResponse)
def preview(export_id: str, c=Depends(get_container), _: View = Depends(author_view)) -> HTMLResponse:
    with write(c) as u:
        html = exp.preview_export(u, c.artifacts, export_id)
    return HTMLResponse(html)


async def _read_upload(c: Any, file: UploadFile, limit_mb: int) -> bytes:
    data = await file.read()
    if len(data) > limit_mb * 1024 * 1024:
        raise PreconditionFailed(ErrorCode.E_PAYLOAD_TOO_LARGE, "文件太大了")
    return data


@router.post("/imports/module", status_code=201, operation_id="transfer_import_module")
async def import_module(
    file: UploadFile = File(...),
    into_world_id: str | None = Form(None),
    c=Depends(get_container),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    data = await _read_upload(c, file, c.config.import_.max_upload_mb)
    with write(c) as u:
        res = imp.load_module(
            u,
            data,
            schema=ExchangeSchemaValidator(),
            filename=file.filename or "module.json",
            into_world_id=into_world_id,
            restorer=c.restorer,
            files=c.import_files,
            max_upload_mb=c.config.import_.max_upload_mb,
        )
    return {**j(res.job), "world_id": res.world_id, "hint": res.hint}


def _submit_import(c: Any, job_id: str, kind: str) -> None:
    importer = c.importers.get(kind)
    c.runner.submit("import", lambda: imp.continue_import(c.uow, job_id, importer), ref_type="import", ref_id=job_id)


@router.post("/imports/rulebook", status_code=202, operation_id="transfer_import_rulebook")
async def import_rulebook(
    file: UploadFile = File(...),
    into_world_id: str | None = Form(None),
    name: str | None = Form(None),
    c=Depends(get_container),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    data = await _read_upload(c, file, c.config.import_.max_upload_mb)
    with write(c) as u:
        job = imp.start_rulebook_import(
            u,
            data,
            filename=file.filename or "rulebook.md",
            config=c.config.import_,
            into_world_id=into_world_id,
            name=name,
            pdf=c.pdf_extractor,
            files=c.import_files,
        )
    _submit_import(c, job.id, "rulebook")
    return j(job)


@router.post("/imports/script", status_code=202, operation_id="transfer_import_script")
async def import_script(
    file: UploadFile = File(...),
    world_id: str | None = Form(None),
    title: str | None = Form(None),
    c=Depends(get_container),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    data = await _read_upload(c, file, c.config.import_.max_upload_mb)
    importer = c.importers.get("script")
    job = importer.prepare(
        c.uow, data, filename=file.filename or "script.txt", title=title, world_id=world_id, config=c.config.import_
    )
    _submit_import(c, job.id, "script")
    return j(job)


@router.get("/imports/{import_id}", operation_id="transfer_import_get")
def get_import(
    import_id: str,
    status: str | None = None,
    kind: str | None = None,
    limit: int = 100,
    cursor: str | None = None,
    c=Depends(get_container),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    with read(c) as u:
        v = imp.get_import(u, import_id, status=status, kind=kind, limit=limit, cursor=cursor)
    return {**j(v.job), "items": j(v.items), "next_cursor": v.next_cursor, "counts": j(v.counts)}


@router.post("/imports/{import_id}/accept", operation_id="transfer_accept")
def accept(import_id: str, body: ItemsIn, c=Depends(get_container), _: View = Depends(author_view)) -> Any:
    with write(c) as u:
        return j(imp.accept_items(u, import_id, None if body.all else body.item_ids))


@router.post("/imports/{import_id}/reject", operation_id="transfer_reject")
def reject(import_id: str, body: ItemsIn, c=Depends(get_container), _: View = Depends(author_view)) -> Any:
    with write(c) as u:
        return j(imp.reject_items(u, import_id, None if body.all else body.item_ids))


@router.post("/imports/{import_id}/resume", status_code=202, operation_id="transfer_resume")
def resume(import_id: str, c=Depends(get_container), _: View = Depends(author_view)) -> Any:
    with write(c) as u:
        job = imp.resume_import(u, import_id)
    _submit_import(c, job.id, job.kind)
    return j(job)
