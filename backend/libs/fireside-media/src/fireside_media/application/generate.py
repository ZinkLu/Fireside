"""生成作业（19-media.md §4.5）：报价 → 建作业 → 后台运行 → 产物落 BlobStore → 建资产 → 可选自动绑定。

``run_generation`` 自己管理事务：只读 UoW 读数据 → **事务外**调 ``gateway.generate`` → 一次写 UoW
写入全部资产与作业终态。进度事件节流后各用一个短写事务写入。
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import Any

from fireside_kernel.blobs import BlobRef, BlobStore
from fireside_kernel.errors import DomainError, ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.events import (
    GenerationCancelled,
    GenerationFailed,
    GenerationProgressed,
    GenerationSucceeded,
    MediaAssetCreated,
)
from fireside_kernel.ids import new_generation_id, new_media_asset_id
from fireside_kernel.paging import Page

from fireside_media.application.bindings import bind, check_binding
from fireside_media.application.compose import resolve_style
from fireside_media.config import MediaConfig
from fireside_media.domain import gen_types
from fireside_media.domain.asset import MediaAsset, MediaProvenance, PromptSnapshot
from fireside_media.domain.binding import Target
from fireside_media.domain.generation import (
    PURPOSES,
    BindTo,
    GenerationJob,
    GenPrompt,
    PromptDraft,
    modality_of,
)
from fireside_media.domain.policy import IMAGE_MIMES, sniff_mime
from fireside_media.domain.ports import ImageProbe, MediaGateway, MediaQuoteEstimator, MediaUow, UowFactory
from fireside_media.domain.style import StylePreset, merge_options

logger = logging.getLogger(__name__)

_DEFAULT_CONFIG = MediaConfig()


def _job_or_404(uow: MediaUow, job_id: str) -> GenerationJob:
    j = uow.generations.get(job_id)
    if j is None:
        raise NotFound("generation", job_id, "生成作业不存在")
    return j


def get_generation(uow: MediaUow, job_id: str) -> GenerationJob:
    return _job_or_404(uow, job_id)


def list_generations(
    uow: MediaUow, world_id: str, *, status: str | None = None, cursor: str | None = None, limit: int = 50
) -> Page[GenerationJob]:
    return uow.generations.list(world_id, status=status, cursor=cursor, limit=max(1, min(int(limit), 200)))


def _check_purpose(purpose: str) -> None:
    if purpose not in PURPOSES:
        raise ValidationError("生成用途不正确", {"purpose": purpose, "allowed": sorted(PURPOSES)})


def _quote_ctx(
    world_id: str,
    job_id: str | None,
    model: str | None,
    style: StylePreset | None,
    draft: PromptDraft | None = None,
    bind_to: BindTo | None = None,
) -> Any:
    entity_id = bind_to.entity_id if bind_to else None
    if entity_id is None and bind_to and bind_to.target and bind_to.target.kind == "entity":
        entity_id = bind_to.target.id
    if entity_id is None and draft and draft.sources.entity_ids:
        entity_id = draft.sources.entity_ids[0]
    act_id = draft.sources.act_id if draft else None
    if act_id is None and bind_to and bind_to.target and bind_to.target.kind == "act":
        act_id = bind_to.target.id
    return gen_types.make_ctx(
        world_id=world_id,
        job_id=job_id,
        act_id=act_id,
        entity_id=entity_id,
        model_override=model or (style.model if style else None),
    )


def quote_generation(
    uow: MediaUow,
    quoter: MediaQuoteEstimator,
    *,
    world_id: str,
    purpose: str,
    options: Mapping[str, Any] | None = None,
    count: int = 1,
    style_preset_id: str | None = None,
    model: str | None = None,
) -> Any:
    """透传 ``mediagen.quote``（零模型调用），解析画风的钉定模型与缺省参数。"""
    _check_purpose(purpose)
    style = resolve_style(uow, world_id, style_preset_id)
    opts = merge_options(style, options)
    q = quoter.quote(gen_types.purpose_value(purpose), opts, int(count), _quote_ctx(world_id, None, model, style))
    logger.info(
        "quote_generation world=%s purpose=%s count=%d model=%s",
        world_id,
        purpose,
        count,
        model or (style.model if style else None),
    )
    return q


def create_generation(
    uow: MediaUow,
    quoter: MediaQuoteEstimator | None,
    *,
    world_id: str,
    purpose: str,
    prompt: GenPrompt | Mapping[str, Any],
    draft: PromptDraft | Mapping[str, Any] | None = None,
    style_preset_id: str | None = None,
    model: str | None = None,
    options: Mapping[str, Any] | None = None,
    count: int = 1,
    bind_to: BindTo | Mapping[str, Any] | None = None,
    title_hint: str | None = None,
    config: MediaConfig = _DEFAULT_CONFIG,
    generation_enabled: bool | None = None,
) -> GenerationJob:
    """校验策略与活动作业上限 → 报价快照 → 建 job(queued)。交给 server 的 TaskRunner 跑 ``run_generation``。"""
    logger.info("create_generation world=%s purpose=%s count=%s model=%s", world_id, purpose, count, model)
    enabled = config.generation_enabled if generation_enabled is None else generation_enabled
    if not enabled:
        logger.warning("generation disabled by policy world=%s", world_id)
        raise PreconditionFailed(ErrorCode.E_MEDIA_POLICY, "生成功能已在设置中关闭", {"world_id": world_id})
    _check_purpose(purpose)
    if uow.worlds.get(world_id) is None:
        raise NotFound("world", world_id, "世界不存在")
    p = GenPrompt.from_dict(prompt)
    if not p.text.strip():
        raise ValidationError("描述不能为空")
    count = int(count)
    if count < 1 or count > config.max_count:
        raise ValidationError("张数超出范围", {"count": count, "max": config.max_count})
    active = uow.generations.active_count(world_id)
    if active >= config.max_active_generations:
        logger.warning("generation limit reached world=%s active=%d", world_id, active)
        raise PreconditionFailed(
            ErrorCode.E_RUN_ACTIVE,
            "这个世界已有生成作业在进行，请稍候",
            {"active": active, "limit": config.max_active_generations},
        )
    style = resolve_style(uow, world_id, style_preset_id)
    d = PromptDraft.from_dict(draft) if isinstance(draft, Mapping) else draft
    if d is not None and d.text.strip() != p.text.strip():
        d = replace(d, user_edited=True)
    bt = BindTo.from_dict(bind_to)
    if bt is not None and bt.target is not None and bt.slot:
        if purpose == "portrait":
            raise ValidationError("画像不自动绑定：在结果里点选设为画像", {"bind_to": bt.to_dict()})
        if check_binding(uow, None, bt.target, bt.slot) != world_id:
            raise ValidationError("绑定目标不在这个世界", {"bind_to": bt.to_dict()})
    opts = merge_options(style, options)
    job_id = new_generation_id()
    quote = None
    if quoter is not None:
        quote = gen_types.as_plain(
            quoter.quote(
                gen_types.purpose_value(purpose), opts, count, _quote_ctx(world_id, job_id, model, style, d, bt)
            )
        )
    now = uow.clock.now()
    job = GenerationJob(
        id=job_id,
        world_id=world_id,
        purpose=purpose,
        prompt=p,
        draft=d,  # type: ignore[arg-type]
        style_preset_id=style.id if style else None,
        model=model or None,
        options=dict(options or {}),
        count=count,
        bind_to=bt,
        status="queued",
        quote=quote,
        title_hint=(title_hint or p.text.strip())[:20],
        created_at=now,
        updated_at=now,
    )
    uow.generations.add(job)
    uow.collect(
        GenerationProgressed(world_id=world_id, job_id=job.id, status="queued", stage="queued", done=0, total=count)
    )
    logger.info("generation queued job=%s world=%s purpose=%s count=%d", job.id, world_id, purpose, count)
    return job


def cancel_generation(uow: MediaUow, job_id: str) -> GenerationJob:
    j = _job_or_404(uow, job_id)
    if j.status == "cancelled":
        return j
    out = j.cancel(uow.clock.now())
    uow.generations.update(out)
    uow.collect(GenerationCancelled(world_id=j.world_id, job_id=j.id))
    logger.info("generation cancelled job=%s (was %s)", job_id, j.status)
    return out


def recover_interrupted(uow: MediaUow) -> list[str]:
    """进程启动时：``queued / running`` → ``failed(E_INTERRUPTED)``（§2.4）。"""
    out: list[str] = []
    now = uow.clock.now()
    for j in uow.generations.active():
        uow.generations.update(j.fail(now, code=ErrorCode.E_INTERRUPTED.value, message="进程重启，作业已中断"))
        uow.collect(GenerationFailed(world_id=j.world_id, job_id=j.id, error_code=ErrorCode.E_INTERRUPTED.value))
        out.append(j.id)
    if out:
        logger.warning("recovered %d interrupted generation job(s): %s", len(out), out)
    return out


# ------------------------------------------------------------------ 运行
class _ProgressSink:
    """把网关的进度回调节流（缺省 1s）写成 ``GenerationProgressed``；每次一个短写事务。"""

    def __init__(
        self, uow_factory: UowFactory, job: GenerationJob, interval_s: float, monotonic: Callable[[], float]
    ) -> None:
        self.uow_factory = uow_factory
        self.job = job
        self.interval_s = interval_s
        self.monotonic = monotonic
        self._last = float("-inf")
        self._lock = threading.Lock()

    def __call__(self, p: Any) -> None:
        now = self.monotonic()
        with self._lock:
            if now - self._last < self.interval_s:
                return
            self._last = now
        stage = str(getattr(getattr(p, "stage", None), "value", getattr(p, "stage", "rendering")))
        done = int(getattr(p, "done", 0) or 0)
        total = int(getattr(p, "total", 0) or self.job.count)
        try:
            with self.uow_factory() as u:
                j = u.generations.get(self.job.id)
                if j is None or j.status != "running":
                    return
                u.generations.update(j.progressed(u.clock.now(), stage=stage, done=done, total=total))
                u.collect(
                    GenerationProgressed(
                        world_id=j.world_id, job_id=j.id, status="running", stage=stage, done=done, total=total
                    )
                )
                u.commit()
            logger.debug("generation progress job=%s stage=%s %d/%d", self.job.id, stage, done, total)
        except Exception:  # noqa: BLE001 - 进度写入失败不影响生成
            logger.exception("failed to record generation progress job=%s", self.job.id)


def _finish_failed(
    uow_factory: UowFactory, job_id: str, *, code: str, message: str, reason: str | None, cancelled: bool = False
) -> GenerationJob | None:
    with uow_factory() as u:
        j = u.generations.get(job_id)
        if j is None:
            return None
        if not j.active:
            logger.info("generation job=%s already %s; not overwriting", job_id, j.status)
            return j
        now = u.clock.now()
        if cancelled:
            out = j.cancel(now)
            u.collect(GenerationCancelled(world_id=j.world_id, job_id=j.id))
        else:
            out = j.fail(now, code=code, message=message, reason=reason)
            u.collect(GenerationFailed(world_id=j.world_id, job_id=j.id, error_code=code))
        u.generations.update(out)
        u.commit()
    logger.info("generation job=%s → %s (%s)", job_id, out.status, code)
    return out


def run_generation(
    uow_factory: UowFactory,
    gateway: MediaGateway,
    blobs: BlobStore,
    image_probe: ImageProbe | None,
    *,
    job_id: str,
    config: MediaConfig = _DEFAULT_CONFIG,
    timeout_s: float | None = None,
    monotonic: Callable[[], float] = time.monotonic,
) -> GenerationJob | None:
    """后台运行一个作业。对 ``status ≠ queued`` 的作业直接返回（幂等）。"""
    # 事务 1：queued → running
    with uow_factory() as u:
        job = u.generations.get(job_id)
        if job is None:
            raise NotFound("generation", job_id, "生成作业不存在")
        if job.status != "queued":
            logger.info("run_generation skip job=%s status=%s", job_id, job.status)
            return job
        job = job.start(u.clock.now())
        u.generations.update(job)
        u.collect(
            GenerationProgressed(
                world_id=job.world_id, job_id=job.id, status="running", stage="submitted", done=0, total=job.count
            )
        )
        u.commit()
    logger.info("generation started job=%s world=%s purpose=%s", job.id, job.world_id, job.purpose)

    # 只读：画风、参考图
    with uow_factory(readonly=True) as u:
        style: StylePreset | None = u.style_presets.get(job.style_preset_id) if job.style_preset_id else None
        if style is None and job.style_preset_id is None:
            style = u.style_presets.default_for(job.world_id)
        ref_assets = list(u.media_assets.by_ids(style.reference_asset_ids)) if style else []
    model_override = job.model or (style.model if style else None)
    ctx = _quote_ctx(job.world_id, job.id, job.model, style, job.draft, job.bind_to)
    references: tuple[Any, ...] = ()
    if ref_assets and modality_of(job.purpose) == "image":
        supports = False
        try:
            spec = gateway.resolve_model(gen_types.purpose_value(job.purpose), ctx)
            supports = "image_to_image" in set(getattr(spec, "capabilities", ()) or ())
        except Exception as exc:  # noqa: BLE001 - 解析失败交给 generate 报错
            logger.warning("resolve_model failed for job=%s: %s", job.id, exc)
        if supports:
            refs = []
            for a in ref_assets:
                try:
                    refs.append(
                        gen_types.make_reference(data=blobs.read(BlobRef(a.blob_ref)), mime=a.mime, role="style")
                    )
                except DomainError:
                    logger.warning("style reference asset=%s content missing; skipped", a.id)
            references = tuple(refs)
        else:
            logger.info("model lacks image_to_image; %d style reference(s) not sent job=%s", len(ref_assets), job.id)
    req = gen_types.make_request(
        purpose=job.purpose,
        prompt=gen_types.make_prompt(
            text=job.prompt.text,
            negative=job.prompt.negative or (style.negative if style else None),
            seed=job.prompt.seed,
        ),
        options=merge_options(style, job.options),
        count=job.count,
        references=references,
        ctx=ctx,
    )

    # 事务外：调模型
    sink = _ProgressSink(uow_factory, job, config.progress_interval_s, monotonic)
    try:
        res = gateway.generate(req, on_progress=sink, timeout_s=timeout_s)
    except DomainError as e:
        cancelled = e.code == ErrorCode.E_CANCELLED
        logger.warning("generation job=%s failed: %s %s", job.id, e.code, e.message)
        return _finish_failed(
            uow_factory,
            job.id,
            code=e.code.value,
            message=e.message,
            reason=e.details.get("reason"),
            cancelled=cancelled,
        )
    except Exception as e:  # noqa: BLE001
        logger.exception("generation job=%s crashed", job.id)
        return _finish_failed(
            uow_factory, job.id, code=ErrorCode.E_INTERNAL.value, message=str(e) or "生成失败", reason=type(e).__name__
        )

    usage = gen_types.as_plain(getattr(res, "usage", None))
    outputs = tuple(getattr(res, "outputs", ()) or ())
    model_name = (usage or {}).get("model") if isinstance(usage, dict) else None
    model_name = model_name or model_override
    provider = model_name.split(":", 1)[0] if model_name and ":" in model_name else None

    # blob 先于写事务落盘；事务失败则成为孤儿由 gc 回收
    stored: list[tuple[Any, Any, str, bytes]] = []
    for i, out in enumerate(outputs):
        data: bytes = out.data
        mime = sniff_mime(data)
        if mime is None:
            logger.warning(
                "generation job=%s output %d has unsupported bytes (declared %s); skipped",
                job.id,
                i,
                getattr(out, "mime", None),
            )
            continue
        if mime in IMAGE_MIMES and image_probe is not None:
            try:
                data = image_probe.strip_metadata(data)
            except Exception:  # noqa: BLE001
                logger.warning("strip_metadata failed for job=%s output %d; storing as-is", job.id, i)
        info = blobs.put(data, mime=mime)
        stored.append((out, info, mime, data))
    if not stored:
        return _finish_failed(
            uow_factory,
            job.id,
            code=ErrorCode.E_PROVIDER_REJECTED.value,
            message="对方没有返回可用的结果",
            reason="content_policy" if outputs == () else "format",
        )
    filtered = int(getattr(res, "filtered", 0) or 0) or max(0, job.count - len(stored))

    # 事务 3：全部产物 + 作业终态
    with uow_factory() as u:
        cur = u.generations.get(job.id)
        if cur is None or cur.status != "running":
            logger.info(
                "generation job=%s is %s after model returned; discarding %d output(s)",
                job.id,
                cur.status if cur else "missing",
                len(stored),
            )
            return cur
        now = u.clock.now()
        snap = PromptSnapshot(
            text=job.prompt.text,
            negative=req.prompt.negative,
            seed=job.prompt.seed,
            style_preset_name=style.name if style else None,
        )
        asset_ids: list[str] = []
        for i, (out, info, mime, _data) in enumerate(stored):
            seed = getattr(out, "seed", None)
            a = MediaAsset(
                id=new_media_asset_id(),
                world_id=job.world_id,
                kind=modality_of(job.purpose),
                role=job.purpose,
                blob_ref=info.ref,
                mime=mime,
                size_bytes=info.size_bytes,
                width=getattr(out, "width", None),
                height=getattr(out, "height", None),
                duration_ms=getattr(out, "duration_ms", None),
                title=f"{job.title_hint} · {i + 1}" if len(stored) > 1 else job.title_hint,
                provenance=MediaProvenance(
                    kind="generated",
                    generation_id=job.id,
                    model=model_name,
                    provider=provider,
                    prompt_snapshot=replace(snap, seed=seed) if seed is not None else snap,
                ),
                created_at=now,
                updated_at=now,
            )
            u.media_assets.add(a)
            u.collect(MediaAssetCreated(world_id=job.world_id, asset_id=a.id))
            asset_ids.append(a.id)
        bt = cur.bind_to
        if bt and bt.target and bt.slot and len(asset_ids) == 1 and job.purpose != "portrait":
            try:
                bind(u, asset_id=asset_ids[0], target=Target.parse(bt.target), slot=bt.slot)
            except DomainError as e:
                logger.warning("auto-bind failed job=%s target=%s slot=%s: %s", job.id, bt.target, bt.slot, e.code)
        elif bt and len(asset_ids) > 1:
            logger.info("job=%s produced %d outputs; auto-bind skipped (user picks)", job.id, len(asset_ids))
        if isinstance(usage, dict) and filtered:
            usage = {**usage, "filtered": filtered}
        done = cur.succeed(now, output_asset_ids=tuple(asset_ids), usage=usage if isinstance(usage, dict) else None)
        u.generations.update(done)
        u.collect(GenerationSucceeded(world_id=job.world_id, job_id=job.id))
        u.commit()
    logger.info("generation succeeded job=%s assets=%s filtered=%d", job.id, asset_ids, filtered)
    return done


__all__ = [
    "cancel_generation",
    "create_generation",
    "get_generation",
    "list_generations",
    "quote_generation",
    "recover_interrupted",
    "run_generation",
]
