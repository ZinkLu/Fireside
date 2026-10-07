"""导出用例（10-export.md §3.2 / §5）。

``ExportService``（产物库 ``ArtifactStore``、渲染器注册表 ``RendererRegistry`` 为字段，由组合根绑定）：

- ``create_export(…)``：建 job → 建文档 → schema 校验 → 存 ``document.json`` →
  同步格式（json / bundle / markdown / html，且未开 prose_polish）当场渲染到 ``ready``；
  否则 ``queued``，由组合根投递 ``render_export``。用例不开事务（组合层 ``@transaction``）。
- ``render_export(job_id, prose=…)``：后台任务体（pdf / foundry / 开了润色的任何格式）。
  显式用 ``TransactionScope``：短写事务置 ``rendering`` → 事务外润色（模型调用）与渲染 → 短写事务置 ``ready | failed``。
- ``get_export`` / ``open_download`` / ``preview_export`` / ``interrupt_unfinished``。

产物读写（``ArtifactStore``，同步文件 IO）、渲染、JSON 解析都经 ``asyncio.to_thread``，不占事件循环。
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, BinaryIO

from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import DomainError, ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.events import EventCollector, ExportReady
from fireside_kernel.ids import BranchId, ChannelId, ExportId, WorldId, new_export_id
from fireside_kernel.repositories import TransactionScope

from fireside_export.application.compose import compose_tree
from fireside_export.application.polish import polish_tree
from fireside_export.application.projections import (
    DEFAULT_VERSION,
    build_module_document,
    build_script_document,
)
from fireside_export.application.registry import RendererRegistry
from fireside_export.domain.errors import ExportFailed
from fireside_export.domain.job import (
    ArtifactInfo,
    ExportError,
    ExportJob,
    ExportKind,
    ExportOptions,
    ExportSnapshot,
    ExportTarget,
)
from fireside_export.domain.ports import (
    Artifact,
    ArtifactStore,
    ExchangeDocument,
    ExportJobRepository,
    ProseGateway,
    Renderer,
)
from fireside_export.domain.tree import RenderTree
from fireside_export.renderers.html import render_html
from fireside_export.renderers.json_ import dump_document
from fireside_export.schema import validate_exchange

if TYPE_CHECKING:
    from fireside_export.application.projections import ExportProjectionService

logger = logging.getLogger(__name__)

DOCUMENT_FILENAME = "document.json"
PREVIEW_FILENAME = "preview.html"


@dataclass(frozen=True, kw_only=True)
class Download:
    stream: BinaryIO
    mime: str
    filename: str
    size_bytes: int


@dataclass(frozen=True, kw_only=True)
class BuiltDocument:
    """``build_document`` 的结果：交换文档 + 快照 + 归属。"""

    doc: ExchangeDocument
    snapshot: ExportSnapshot
    world_id: WorldId | None
    channel_id: ChannelId | None


@dataclass(frozen=True, kw_only=True)
class _Rendered:
    ref: str
    info: ArtifactInfo


# ====================================================================== 纯函数
async def _render(
    renderer: Renderer, doc: ExchangeDocument, options: ExportOptions, tree: RenderTree | None = None
) -> Artifact:
    if tree is None and renderer.needs_tree:
        tree = await asyncio.to_thread(compose_tree, doc, options)
    return await renderer.render(doc, tree, options)


def _coerce_target(target: ExportTarget | Mapping[str, str | None]) -> ExportTarget:
    if isinstance(target, ExportTarget):
        return target
    world_id, branch_id = target.get("world_id"), target.get("branch_id")
    return ExportTarget(
        world_id=WorldId(world_id) if world_id else None, branch_id=BranchId(branch_id) if branch_id else None
    )


def _ready_event(job: ExportJob) -> ExportReady:
    return ExportReady(
        export_id=job.id, kind=job.kind, status=job.status, world_id=job.world_id, channel_id=job.channel_id
    )


# ====================================================================== 用例
class ExportService(BaseService):
    """导出用例：建文档、同步 / 后台渲染、下载与预览。"""

    clock: Clock
    exports: ExportJobRepository
    collector: EventCollector
    transaction: TransactionScope
    artifacts: ArtifactStore
    registry: RendererRegistry
    export_projection_service: ExportProjectionService

    async def build_document(
        self,
        *,
        kind: ExportKind,
        target: ExportTarget,
        fmt: str,
        options: ExportOptions,
        export_id: ExportId,
        version: str = DEFAULT_VERSION,
    ) -> BuiltDocument:
        """取齐输入（只读）→ 纯函数构建 → schema 校验。"""
        now = self.clock.now()
        media = options.media_for(fmt)
        if kind == "module":
            if not target.world_id:
                raise ValidationError("导出模组需要指定世界", {"target": "world_id"})
            mi = await self.export_projection_service.gather_module(target.world_id, include_media=media)
            doc = build_module_document(mi, export_id=export_id, options=options, generated_at=now, version=version)
            snap = ExportSnapshot(world_updated_at=mi.world.updated_at)
            world_id, channel_id = mi.world.id, None
        elif kind == "script":
            if not target.branch_id:
                raise ValidationError("导出剧本需要指定一条线", {"target": "branch_id"})
            si = await self.export_projection_service.gather_script(target.branch_id, include_media=media)
            doc = build_script_document(si, export_id=export_id, options=options, generated_at=now, version=version)
            snap = ExportSnapshot(branch_tip_act_id=si.branch.tip_act_id, world_updated_at=si.world.updated_at)
            world_id, channel_id = si.world.id, si.channel.id
        else:
            raise ValidationError("不认识的导出种类", {"kind": kind})
        errors = await asyncio.to_thread(validate_exchange, doc)
        if errors:
            logger.error(
                "exchange document failed its own schema export=%s errors=%s",
                export_id,
                [(e.json_path, e.message) for e in errors[:10]],
            )
            raise ExportFailed(
                f"导出文档没有通过格式校验：{errors[0].json_path} {errors[0].message}",
                {"errors": [e.to_dict() for e in errors[:50]]},
            )
        logger.debug("exchange document built export=%s kind=%s world=%s", export_id, kind, world_id)
        return BuiltDocument(doc=doc, snapshot=snap, world_id=world_id, channel_id=channel_id)

    async def _put(self, job_id: ExportId, art: Artifact) -> _Rendered:
        ref = await asyncio.to_thread(self.artifacts.put, job_id, art.filename, art.data, art.mime)
        return _Rendered(ref=ref, info=ArtifactInfo(mime=art.mime, size_bytes=len(art.data), filename=art.filename))

    async def _read_document(self, ref: str) -> ExchangeDocument:
        raw = await asyncio.to_thread(self.artifacts.read, ref)
        doc: ExchangeDocument = await asyncio.to_thread(json.loads, raw)
        return doc

    async def create_export(
        self,
        *,
        kind: ExportKind,
        target: ExportTarget | Mapping[str, str | None],
        format: str,
        options: ExportOptions | None = None,
        version: str = DEFAULT_VERSION,
    ) -> ExportJob:
        """同步格式当场渲染（零模型调用，可在写事务内）；需要后台的格式只建 ``queued`` 的 job。"""
        options = options or ExportOptions()
        renderer = self.registry.get(format)  # 未知格式 → E_VALIDATION
        tgt = _coerce_target(target)
        job_id = new_export_id()
        logger.info(
            "create export job=%s kind=%s format=%s target=%s polish=%s",
            job_id,
            kind,
            format,
            tgt,
            options.prose_polish,
        )
        built = await self.build_document(
            kind=kind, target=tgt, fmt=format, options=options, export_id=job_id, version=version
        )
        doc_ref = await asyncio.to_thread(
            self.artifacts.put, job_id, DOCUMENT_FILENAME, dump_document(built.doc), "application/json"
        )
        now = self.clock.now()
        job = ExportJob(
            id=job_id,
            kind=kind,
            target=tgt,
            format=format,
            options=options,
            status="queued",
            world_id=built.world_id,
            channel_id=built.channel_id,
            document_ref=doc_ref,
            snapshot=built.snapshot,
            created_at=now,
            updated_at=now,
        )
        if renderer.is_async or options.prose_polish:
            await self.exports.add(job)
            logger.info("export queued for background rendering job=%s format=%s", job_id, format)
            return job
        try:
            rendered = await self._put(job_id, await _render(renderer, built.doc, options))
            job = job.ready(self.clock.now(), artifact_ref=rendered.ref, artifact=rendered.info)
        except DomainError as exc:
            logger.exception("sync render failed job=%s format=%s", job_id, format)
            job = job.failed(self.clock.now(), code=exc.code.value, message=exc.message, renderer=format)
        except Exception as exc:  # noqa: BLE001 - 渲染缺陷记为失败，不留半个产物
            logger.exception("sync render crashed job=%s format=%s", job_id, format)
            job = job.failed(
                self.clock.now(), code=ErrorCode.E_EXPORT_FAILED.value, message=f"渲染失败：{exc}", renderer=format
            )
        await self.exports.add(job)
        self.collector.collect(_ready_event(job))
        logger.info("export finished job=%s status=%s", job.id, job.status)
        return job

    async def render_export(self, job_id: ExportId, *, prose: ProseGateway | None = None) -> ExportJob:
        """后台任务体。模型调用（润色）发生在两段短写事务之间，不在事务内。"""
        async with self.transaction():
            job = await self.get_export(job_id)
            if job.status in ("ready", "failed"):
                logger.info("render_export: job=%s already %s", job_id, job.status)
                return job
            job = job.rendering(self.clock.now())
            await self.exports.update(job)
        logger.info("render export start job=%s format=%s polish=%s", job_id, job.format, job.options.prose_polish)
        snapshot = job.snapshot
        outcome: _Rendered | ExportError
        try:
            renderer = self.registry.get(job.format)
            doc = await self._read_document(job.document_ref or f"{job_id}/{DOCUMENT_FILENAME}")
            tree = await asyncio.to_thread(compose_tree, doc, job.options) if renderer.needs_tree else None
            if job.options.prose_polish and tree is not None:
                if prose is None:
                    logger.warning("prose_polish requested but no ProseGateway configured job=%s", job_id)
                    snapshot = replace(snapshot, polish_note="润色未完成：没有可用的润色服务")
                else:
                    res = await polish_tree(tree, prose, job_id=job_id)
                    tree = res.tree
                    snapshot = replace(snapshot, llm_calls=snapshot.llm_calls + res.calls, polish_note=res.note)
            outcome = await self._put(job_id, await renderer.render(doc, tree, job.options))
        except DomainError as exc:
            logger.warning("render export failed job=%s code=%s message=%s", job_id, exc.code, exc.message)
            rend = exc.details.get("renderer")
            outcome = ExportError(code=exc.code.value, message=exc.message, renderer=str(rend) if rend else job.format)
        except Exception as exc:  # noqa: BLE001
            logger.exception("render export crashed job=%s", job_id)
            outcome = ExportError(code=ErrorCode.E_EXPORT_FAILED.value, message=f"渲染失败：{exc}", renderer=job.format)
        async with self.transaction():
            cur = await self.get_export(job_id)
            now = self.clock.now()
            if isinstance(outcome, _Rendered):
                cur = cur.ready(now, artifact_ref=outcome.ref, artifact=outcome.info, snapshot=snapshot)
            else:
                cur = replace(cur, snapshot=snapshot).failed(
                    now, code=outcome.code, message=outcome.message, renderer=outcome.renderer
                )
            await self.exports.update(cur)
            self.collector.collect(_ready_event(cur))
        logger.info("render export done job=%s status=%s llm_calls=%d", job_id, cur.status, cur.snapshot.llm_calls)
        return cur

    async def get_export(self, job_id: ExportId) -> ExportJob:
        job = await self.exports.get(job_id)
        if job is None:
            raise NotFound("export", job_id)
        return job

    async def delete_export(self, job_id: ExportId) -> None:
        job = await self.get_export(job_id)
        if job.status in ("queued", "rendering"):
            raise PreconditionFailed(ErrorCode.E_EXPORT_ACTIVE, "导出正在生成，请完成后再删除", {"export_id": job_id})
        await self.exports.delete(job_id)
        logger.info("export deleted job=%s", job_id)

    async def open_download(self, job_id: ExportId) -> Download:
        job = await self.get_export(job_id)
        if job.status == "failed":
            raise ExportFailed(job.error.message if job.error else "导出失败", {"export_id": job_id})
        if job.status != "ready" or not job.artifact_ref or job.artifact is None:
            raise ValidationError("导出还没有完成", {"export_id": job_id, "status": job.status})
        logger.info("download export job=%s file=%s", job_id, job.artifact.filename)
        stream = await asyncio.to_thread(self.artifacts.open, job.artifact_ref)
        size = await asyncio.to_thread(self.artifacts.size, job.artifact_ref)
        return Download(stream=stream, mime=job.artifact.mime, filename=job.artifact.filename, size_bytes=size)

    async def preview_export(self, job_id: ExportId) -> str:
        """任何有文档的 job 都可预览；首次生成后缓存于 job 目录（不重算）。"""
        job = await self.get_export(job_id)
        if not job.document_ref:
            raise ExportFailed("这次导出没有可预览的内容", {"export_id": job_id})
        ref = f"{job_id}/{PREVIEW_FILENAME}"
        if await asyncio.to_thread(self.artifacts.exists, ref):
            logger.debug("preview cache hit job=%s", job_id)
            return (await asyncio.to_thread(self.artifacts.read, ref)).decode("utf-8")
        doc = await self._read_document(job.document_ref)
        html = await asyncio.to_thread(_preview_html, doc, job.options)
        await asyncio.to_thread(self.artifacts.put, job_id, PREVIEW_FILENAME, html.encode("utf-8"), "text/html")
        logger.info("preview rendered and cached job=%s", job_id)
        return html

    async def interrupt_unfinished(self) -> list[str]:
        """进程重启：``rendering`` 的 job → ``failed(E_INTERRUPTED)``；文档已存，用户可预览或重新发起。"""
        out: list[str] = []
        for job in await self.exports.list(status="rendering"):
            await self.exports.update(
                job.failed(
                    self.clock.now(),
                    code=ErrorCode.E_INTERRUPTED.value,
                    message="导出被中断，请重新发起",
                    renderer=job.format,
                )
            )
            out.append(job.id)
        if out:
            logger.warning("interrupted export jobs marked failed: %s", out)
        return out


def _preview_html(doc: ExchangeDocument, options: ExportOptions) -> str:
    return render_html(compose_tree(doc, options), options.locale)
