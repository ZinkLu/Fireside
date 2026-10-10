"""导出 / 导入（30-contracts/01-rest-api.md §10）。"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fireside_export import ExportOptions, LlmProseGateway
from fireside_kernel.errors import ErrorCode, PreconditionFailed
from fireside_kernel.ids import BranchId, ExportId, ImportId, ImportItemId, WorldId
from pydantic import BaseModel, Field

from fireside_server.container import Container
from fireside_server.deps import (
    View,
    author_view,
    export_service,
    get_container,
    import_review_service,
    import_runner_service,
    importer_registry,
    media_restore_service,
    module_loader_service,
    read,
    rulebook_import_service,
    write,
)
from fireside_server.dto import j

if TYPE_CHECKING:
    from fireside_export.application import ExportService
    from fireside_import.application import (
        ImporterRegistry,
        ImportReviewService,
        ImportRunnerService,
        ModuleLoaderService,
        RulebookImportService,
    )
    from fireside_media.application import MediaRestoreService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["transfer"])


class ExportIn(BaseModel):
    kind: Literal["module", "script"]
    world_id: WorldId | None = None
    branch_id: BranchId | None = None
    format: Literal["json", "bundle", "markdown", "html", "pdf", "foundry"] = "json"
    options: dict[str, Any] = Field(default_factory=dict)


class ItemsIn(BaseModel):
    item_ids: list[ImportItemId] | None = None
    all: bool = False


def _submit_render(c: Container, exports: ExportService, job_id: ExportId) -> None:
    prose = LlmProseGateway(c.gateway)

    async def job() -> object:
        return await exports.render_export(job_id, prose=prose)

    c.runner.submit("export", job, ref_type="export", ref_id=job_id)


@router.post("/exports", operation_id="transfer_export")
async def create_export(
    body: ExportIn,
    c: Container = Depends(get_container),
    exports: ExportService = Depends(export_service),
    _: View = Depends(author_view),
) -> JSONResponse:
    options = ExportOptions(**body.options) if body.options else ExportOptions()
    target = {"world_id": body.world_id} if body.kind == "module" else {"branch_id": body.branch_id}
    async with write(c):
        job = await exports.create_export(kind=body.kind, target=target, format=body.format, options=options)
    if job.status == "queued":
        _submit_render(c, exports, job.id)
        return JSONResponse(j(job), status_code=202)
    return JSONResponse(j(job), status_code=201)


@router.get("/exports/{export_id}", operation_id="transfer_export_get")
async def get_export(
    export_id: ExportId,
    c: Container = Depends(get_container),
    exports: ExportService = Depends(export_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with read(c):
        return j(await exports.get_export(export_id))


@router.delete("/exports/{export_id}", status_code=204, operation_id="transfer_export_delete")
async def delete_export(
    export_id: ExportId,
    c: Container = Depends(get_container),
    exports: ExportService = Depends(export_service),
    _: View = Depends(author_view),
) -> Response:
    from fireside_store import add_post_commit_hook

    async def remove_artifacts() -> None:
        await asyncio.to_thread(c.artifacts.delete_job, export_id)

    async with write(c):
        await exports.delete_export(export_id)
        add_post_commit_hook(remove_artifacts)
    return Response(status_code=204)


@router.get("/exports/{export_id}/download", operation_id="transfer_download")
async def download(
    export_id: ExportId,
    c: Container = Depends(get_container),
    exports: ExportService = Depends(export_service),
    _: View = Depends(author_view),
) -> StreamingResponse:
    async with read(c):
        d = await exports.open_download(export_id)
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
async def preview(
    export_id: ExportId,
    c: Container = Depends(get_container),
    exports: ExportService = Depends(export_service),
    _: View = Depends(author_view),
) -> HTMLResponse:
    # 只读路径：preview 只读数据库，渲染结果缓存到 job 目录（文件写，不走数据库事务）。
    async with read(c):
        html = await exports.preview_export(export_id)
    return HTMLResponse(html)


async def _read_upload(file: UploadFile, limit_mb: int) -> bytes:
    data = await file.read(limit_mb * 1024 * 1024 + 1)
    if len(data) > limit_mb * 1024 * 1024:
        raise PreconditionFailed(ErrorCode.E_PAYLOAD_TOO_LARGE, "文件太大了")
    return data


@router.post("/imports/module", status_code=201, operation_id="transfer_import_module")
async def import_module(
    file: UploadFile = File(...),
    into_world_id: WorldId | None = Form(None),
    c: Container = Depends(get_container),
    loader: ModuleLoaderService = Depends(module_loader_service),
    media_restore: MediaRestoreService = Depends(media_restore_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    data = await _read_upload(file, c.config.import_.max_upload_mb)
    async with write(c):
        res = await loader.load_module(
            data,
            filename=file.filename or "module.json",
            into_world_id=into_world_id,
            restorer=media_restore.restore_imported_asset,
            files=c.import_files,
            max_upload_mb=c.config.import_.max_upload_mb,
        )
    return {**j(res.job), "world_id": res.world_id, "hint": res.hint}


def _submit_import(c: Container, job_id: ImportId, kind: str) -> None:
    c.submit_import(job_id, kind)


@router.post("/imports/rulebook", status_code=202, operation_id="transfer_import_rulebook")
async def import_rulebook(
    file: UploadFile = File(...),
    into_world_id: WorldId | None = Form(None),
    name: str | None = Form(None),
    c: Container = Depends(get_container),
    rulebooks: RulebookImportService = Depends(rulebook_import_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    data = await _read_upload(file, c.config.import_.max_upload_mb)
    async with write(c):
        job = await rulebooks.start_rulebook_import(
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


@router.post("/imports/novel", status_code=202, operation_id="transfer_import_novel")
async def import_novel(
    file: UploadFile = File(...),
    into_world_id: WorldId | None = Form(None),
    name: str | None = Form(None),
    c: Container = Depends(get_container),
    rulebooks: RulebookImportService = Depends(rulebook_import_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    """小说/世界资料复用可恢复的分块导入，抽取提示与原始资料类型随 job 持久化。"""
    data = await _read_upload(file, c.config.import_.max_upload_mb)
    async with write(c):
        job = await rulebooks.start_rulebook_import(
            data,
            filename=file.filename or "novel.txt",
            config=c.config.import_,
            into_world_id=into_world_id,
            name=name,
            pdf=c.pdf_extractor,
            files=c.import_files,
            source_kind="novel",
        )
    _submit_import(c, job.id, "rulebook")
    return j(job)


@router.post("/imports/script", status_code=202, operation_id="transfer_import_script")
async def import_script(
    file: UploadFile = File(...),
    world_id: WorldId | None = Form(None),
    title: str | None = Form(None),
    c: Container = Depends(get_container),
    registry: ImporterRegistry = Depends(importer_registry),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    data = await _read_upload(file, c.config.import_.max_upload_mb)
    if "script" not in registry.kinds():
        raise PreconditionFailed(ErrorCode.E_VALIDATION, "本安装没有启用剧本导入")
    job = await registry.script.prepare(
        data,
        filename=file.filename or "script.txt",
        title=title,
        world_id=world_id,
        config=c.config.import_,
    )
    _submit_import(c, job.id, "script")
    return j(job)


@router.get("/imports/{import_id}", operation_id="transfer_import_get")
async def get_import(
    import_id: ImportId,
    status: Literal["proposed", "accepted", "rejected", "conflicted"] | None = None,
    kind: Literal["entity", "fact"] | None = None,
    limit: int = 100,
    cursor: str | None = None,
    c: Container = Depends(get_container),
    review: ImportReviewService = Depends(import_review_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with read(c):
        v = await review.get_import(import_id, status=status, kind=kind, limit=limit, cursor=cursor)
    return {**j(v.job), "items": j(v.items), "next_cursor": v.next_cursor, "counts": j(v.counts)}


@router.post("/imports/{import_id}/accept", operation_id="transfer_accept")
async def accept(
    import_id: ImportId,
    body: ItemsIn,
    c: Container = Depends(get_container),
    review: ImportReviewService = Depends(import_review_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        return j(await review.accept_items(import_id, None if body.all else body.item_ids))


@router.post("/imports/{import_id}/reject", operation_id="transfer_reject")
async def reject(
    import_id: ImportId,
    body: ItemsIn,
    c: Container = Depends(get_container),
    review: ImportReviewService = Depends(import_review_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        return j(await review.reject_items(import_id, None if body.all else body.item_ids))


@router.post("/imports/{import_id}/resume", status_code=202, operation_id="transfer_resume")
async def resume(
    import_id: ImportId,
    c: Container = Depends(get_container),
    runner: ImportRunnerService = Depends(import_runner_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c):
        job = await runner.resume_import(import_id)
    _submit_import(c, job.id, job.kind)
    return j(job)
