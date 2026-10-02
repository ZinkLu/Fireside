"""导出用例（10-export.md §3.2 / §5）。

- ``create_export(uow, artifacts, …)``：建 job → 建文档 → schema 校验 → 存 ``document.json`` →
  同步格式（json / bundle / markdown / html，且未开 prose_polish）当场渲染到 ``ready``；
  否则 ``queued``，由组合根投递 ``render_export``。用例不 commit。
- ``render_export(uow_factory, artifacts, job_id, …)``：后台任务体（pdf / foundry / 开了润色的任何格式）。
  显式拿 ``uow_factory``：短写事务置 ``rendering`` → 事务外润色（模型调用）与渲染 → 短写事务置 ``ready | failed``。
- ``get_export`` / ``open_download`` / ``preview_export`` / ``interrupt_unfinished``。
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import Any, BinaryIO

from fireside_kernel.errors import DomainError, ErrorCode, NotFound, ValidationError
from fireside_kernel.events import ExportReady
from fireside_kernel.ids import new_export_id

from fireside_export.application.compose import compose_tree
from fireside_export.application.polish import polish_tree
from fireside_export.application.projections import (
    DEFAULT_VERSION,
    build_module_document,
    build_script_document,
    gather_module,
    gather_script,
)
from fireside_export.application.registry import RendererRegistry
from fireside_export.domain.errors import ExportFailed
from fireside_export.domain.job import (
    ArtifactInfo,
    ExportJob,
    ExportKind,
    ExportOptions,
    ExportSnapshot,
    ExportTarget,
)
from fireside_export.domain.ports import ArtifactStore, ExchangeDocument, ProseGateway, Renderer
from fireside_export.renderers.html import render_html
from fireside_export.renderers.json_ import dump_document
from fireside_export.schema import validate_exchange

logger = logging.getLogger(__name__)

DOCUMENT_FILENAME = "document.json"
PREVIEW_FILENAME = "preview.html"


@dataclass(frozen=True, kw_only=True)
class Download:
    stream: BinaryIO
    mime: str
    filename: str
    size_bytes: int


# ====================================================================== 文档
def build_document(
    uow: Any,
    *,
    kind: ExportKind,
    target: ExportTarget,
    fmt: str,
    options: ExportOptions,
    export_id: str,
    version: str = DEFAULT_VERSION,
) -> tuple[ExchangeDocument, ExportSnapshot, str | None, str | None]:
    """取齐输入 → 纯函数构建 → schema 校验。返回 (doc, snapshot, world_id, channel_id)。"""
    now = uow.clock.now()
    media = options.media_for(fmt)
    if kind == "module":
        if not target.world_id:
            raise ValidationError("导出模组需要指定世界", {"target": "world_id"})
        mi = gather_module(uow, target.world_id, include_media=media)
        doc = build_module_document(mi, export_id=export_id, options=options, generated_at=now, version=version)
        snap = ExportSnapshot(world_updated_at=mi.world.updated_at)
        world_id, channel_id = mi.world.id, None
    elif kind == "script":
        if not target.branch_id:
            raise ValidationError("导出剧本需要指定一条线", {"target": "branch_id"})
        si = gather_script(uow, target.branch_id, include_media=media)
        doc = build_script_document(si, export_id=export_id, options=options, generated_at=now, version=version)
        snap = ExportSnapshot(branch_tip_act_id=si.branch.tip_act_id, world_updated_at=si.world.updated_at)
        world_id, channel_id = si.world.id, si.channel.id
    else:
        raise ValidationError("不认识的导出种类", {"kind": kind})
    errors = validate_exchange(doc)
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
    return doc, snap, world_id, channel_id


def _render(renderer: Renderer, doc: ExchangeDocument, options: ExportOptions, tree_override: Any | None = None) -> Any:
    tree = tree_override
    if tree is None and renderer.needs_tree:
        tree = compose_tree(doc, options)
    return renderer.render(doc, tree, options)


def _coerce_target(target: ExportTarget | Mapping[str, Any]) -> ExportTarget:
    if isinstance(target, ExportTarget):
        return target
    return ExportTarget(world_id=target.get("world_id"), branch_id=target.get("branch_id"))


# ====================================================================== 用例
def create_export(
    uow: Any,
    artifacts: ArtifactStore,
    *,
    kind: ExportKind,
    target: ExportTarget | Mapping[str, Any],
    format: str,
    options: ExportOptions | None = None,
    registry: RendererRegistry | None = None,
    version: str = DEFAULT_VERSION,
) -> ExportJob:
    options = options or ExportOptions()
    registry = registry or RendererRegistry.default()
    renderer = registry.get(format)  # 未知格式 → E_VALIDATION
    tgt = _coerce_target(target)
    job_id = new_export_id()
    logger.info(
        "create export job=%s kind=%s format=%s target=%s polish=%s", job_id, kind, format, tgt, options.prose_polish
    )
    doc, snap, world_id, channel_id = build_document(
        uow, kind=kind, target=tgt, fmt=format, options=options, export_id=job_id, version=version
    )
    doc_ref = artifacts.put(job_id, DOCUMENT_FILENAME, dump_document(doc), "application/json")
    now = uow.clock.now()
    job = ExportJob(
        id=job_id,
        kind=kind,
        target=tgt,
        format=format,
        options=options,
        status="queued",
        world_id=world_id,
        channel_id=channel_id,
        document_ref=doc_ref,
        snapshot=snap,
        created_at=now,
        updated_at=now,
    )
    if renderer.is_async or options.prose_polish:
        uow.exports.add(job)
        logger.info("export queued for background rendering job=%s format=%s", job_id, format)
        return job
    try:
        art = _render(renderer, doc, options)
        ref = artifacts.put(job_id, art.filename, art.data, art.mime)
        job = job.ready(
            uow.clock.now(),
            artifact_ref=ref,
            artifact=ArtifactInfo(mime=art.mime, size_bytes=len(art.data), filename=art.filename),
        )
    except DomainError as exc:
        logger.exception("sync render failed job=%s format=%s", job_id, format)
        job = job.failed(uow.clock.now(), code=exc.code.value, message=exc.message, renderer=format)
    except Exception as exc:  # noqa: BLE001 - 渲染缺陷记为失败，不留半个产物
        logger.exception("sync render crashed job=%s format=%s", job_id, format)
        job = job.failed(
            uow.clock.now(), code=ErrorCode.E_EXPORT_FAILED.value, message=f"渲染失败：{exc}", renderer=format
        )
    uow.exports.add(job)
    uow.collect(
        ExportReady(export_id=job.id, kind=job.kind, status=job.status, world_id=world_id, channel_id=channel_id)
    )
    logger.info("export finished job=%s status=%s", job.id, job.status)
    return job


def render_export(
    uow_factory: Callable[..., Any],
    artifacts: ArtifactStore,
    job_id: str,
    *,
    registry: RendererRegistry | None = None,
    prose: ProseGateway | None = None,
) -> ExportJob:
    """后台任务体。模型调用（润色）发生在两段短写事务之间，不在事务内。"""
    registry = registry or RendererRegistry.default()
    with uow_factory() as u:
        job = get_export(u, job_id)
        if job.status in ("ready", "failed"):
            logger.info("render_export: job=%s already %s", job_id, job.status)
            return job
        job = job.rendering(u.clock.now())
        u.exports.update(job)
        u.commit()
    logger.info("render export start job=%s format=%s", job_id, job.format)
    snapshot = job.snapshot
    try:
        renderer = registry.get(job.format)
        doc = json.loads(artifacts.read(job.document_ref or f"{job_id}/{DOCUMENT_FILENAME}"))
        tree = compose_tree(doc, job.options) if renderer.needs_tree else None
        if job.options.prose_polish and tree is not None:
            if prose is None:
                logger.warning("prose_polish requested but no ProseGateway configured job=%s", job_id)
                snapshot = replace(snapshot, polish_note="润色未完成：没有可用的润色服务")
            else:
                res = polish_tree(tree, prose, job_id=job_id)
                tree = res.tree
                snapshot = replace(snapshot, llm_calls=snapshot.llm_calls + res.calls, polish_note=res.note)
        art = renderer.render(doc, tree, job.options)
        ref = artifacts.put(job_id, art.filename, art.data, art.mime)
        outcome: tuple[str, Any] = (
            "ready",
            (ref, ArtifactInfo(mime=art.mime, size_bytes=len(art.data), filename=art.filename)),
        )
    except DomainError as exc:
        logger.warning("render export failed job=%s code=%s message=%s", job_id, exc.code, exc.message)
        outcome = ("failed", (exc.code.value, exc.message, exc.details.get("renderer") or job.format))
    except Exception as exc:  # noqa: BLE001
        logger.exception("render export crashed job=%s", job_id)
        outcome = ("failed", (ErrorCode.E_EXPORT_FAILED.value, f"渲染失败：{exc}", job.format))
    with uow_factory() as u:
        cur = get_export(u, job_id)
        now = u.clock.now()
        if outcome[0] == "ready":
            ref, info = outcome[1]
            cur = cur.ready(now, artifact_ref=ref, artifact=info, snapshot=snapshot)
        else:
            code, msg, rend = outcome[1]
            cur = replace(cur, snapshot=snapshot).failed(now, code=code, message=msg, renderer=rend)
        u.exports.update(cur)
        u.collect(
            ExportReady(
                export_id=cur.id, kind=cur.kind, status=cur.status, world_id=cur.world_id, channel_id=cur.channel_id
            )
        )
        u.commit()
    logger.info("render export done job=%s status=%s llm_calls=%d", job_id, cur.status, cur.snapshot.llm_calls)
    return cur


def get_export(uow: Any, job_id: str) -> ExportJob:
    job = uow.exports.get(job_id)
    if job is None:
        raise NotFound("export", job_id)
    return job


def open_download(uow: Any, artifacts: ArtifactStore, job_id: str) -> Download:
    job = get_export(uow, job_id)
    if job.status == "failed":
        raise ExportFailed(job.error.message if job.error else "导出失败", {"export_id": job_id})
    if job.status != "ready" or not job.artifact_ref or job.artifact is None:
        raise ValidationError("导出还没有完成", {"export_id": job_id, "status": job.status})
    logger.info("download export job=%s file=%s", job_id, job.artifact.filename)
    return Download(
        stream=artifacts.open(job.artifact_ref),
        mime=job.artifact.mime,
        filename=job.artifact.filename,
        size_bytes=artifacts.size(job.artifact_ref),
    )


def preview_export(uow: Any, artifacts: ArtifactStore, job_id: str) -> str:
    """任何有文档的 job 都可预览；首次生成后缓存于 job 目录（不重算）。"""
    job = get_export(uow, job_id)
    if not job.document_ref:
        raise ExportFailed("这次导出没有可预览的内容", {"export_id": job_id})
    ref = f"{job_id}/{PREVIEW_FILENAME}"
    if artifacts.exists(ref):
        logger.debug("preview cache hit job=%s", job_id)
        return artifacts.read(ref).decode("utf-8")
    doc = json.loads(artifacts.read(job.document_ref))
    html = render_html(compose_tree(doc, job.options), job.options.locale)
    artifacts.put(job_id, PREVIEW_FILENAME, html.encode("utf-8"), "text/html")
    logger.info("preview rendered and cached job=%s", job_id)
    return html


def interrupt_unfinished(uow: Any) -> list[str]:
    """进程重启：``rendering`` 的 job → ``failed(E_INTERRUPTED)``；文档已存，用户可预览或重新发起。"""
    out: list[str] = []
    for job in uow.exports.list(status="rendering"):
        uow.exports.update(
            job.failed(
                uow.clock.now(),
                code=ErrorCode.E_INTERRUPTED.value,
                message="导出被中断，请重新发起",
                renderer=job.format,
            )
        )
        out.append(job.id)
    if out:
        logger.warning("interrupted export jobs marked failed: %s", out)
    return out
