"""生成作业（19-media.md §4.5）：报价 → 建作业 → 后台运行 → 产物落 BlobStore → 建资产 → 可选自动绑定。

``run_generation`` 是后台任务的一步，自己管理短事务（注入的 ``TransactionScope``，CONVENTIONS §3）：
短写事务（queued → running + 读画风）→ **事务外** ``await gateway.generate`` → 一次写事务写入全部资产与作业终态。
进度事件节流后各用一个短写事务写入（独立的子任务，各自的会话）。其余用例照常：不开事务。
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, cast

from fireside_ioc import BaseService
from fireside_kernel.blobs import BlobInfo, BlobRef, BlobStore
from fireside_kernel.clock import Clock
from fireside_kernel.context import write_transaction
from fireside_kernel.errors import DomainError, ErrorCode, NotFound, PreconditionFailed, ValidationError
from fireside_kernel.events import (
    EventCollector,
    GenerationCancelled,
    GenerationFailed,
    GenerationProgressed,
    GenerationSucceeded,
    MediaAssetCreated,
)
from fireside_kernel.ids import (
    ActId,
    ChannelId,
    EntityId,
    GenerationId,
    MediaAssetId,
    StylePresetId,
    WorldId,
    new_generation_id,
    new_media_asset_id,
)
from fireside_kernel.paging import Page
from fireside_mediagen.types import GeneratedBlob, MediaCallContext, MediaQuote, Progress, ReferenceInput
from fireside_world.domain.ports import WorldRepository

from fireside_media.config import MediaConfig
from fireside_media.domain import gen_types
from fireside_media.domain.asset import MediaAsset, MediaProvenance, PromptSnapshot
from fireside_media.domain.gen_types import JsonValue
from fireside_media.domain.generation import (
    PURPOSES,
    BindTo,
    GenerationJob,
    GenPrompt,
    MediaPurposeName,
    PromptDraft,
    PromptSources,
    modality_of,
)
from fireside_media.domain.policy import AUDIO_MIMES, IMAGE_MIMES, sniff_mime
from fireside_media.domain.ports import (
    AudioProbe,
    GenerationJobRepository,
    ImageProbe,
    MediaAssetRepository,
    MediaGateway,
    MediaQuoteEstimator,
    StylePresetRepository,
    TransactionScope,
)
from fireside_media.domain.style import StylePreset, merge_options

if TYPE_CHECKING:
    from fireside_media.application.bindings import MediaBindingService
    from fireside_media.application.compose import MediaComposeService

logger = logging.getLogger(__name__)


def _check_purpose(purpose: str) -> MediaPurposeName:
    if purpose not in PURPOSES:
        raise ValidationError("生成用途不正确", {"purpose": purpose, "allowed": sorted(PURPOSES)})
    return cast(MediaPurposeName, purpose)  # 已按 PURPOSES 校验


def _quote_ctx(
    world_id: WorldId,
    job_id: GenerationId | None,
    model: str | None,
    style: StylePreset | None,
    draft: PromptDraft | None = None,
    bind_to: BindTo | None = None,
    channel_id: ChannelId | None = None,
) -> MediaCallContext:
    entity_id = bind_to.entity_id if bind_to else None
    if entity_id is None and bind_to and bind_to.target and bind_to.target.kind == "entity":
        entity_id = EntityId(bind_to.target.id)
    if entity_id is None and draft and draft.sources.entity_ids:
        entity_id = draft.sources.entity_ids[0]
    act_id = draft.sources.act_id if draft else None
    if act_id is None and bind_to and bind_to.target and bind_to.target.kind == "act":
        act_id = ActId(bind_to.target.id)
    return gen_types.make_ctx(
        world_id=world_id,
        job_id=job_id,
        act_id=act_id,
        entity_id=entity_id,
        channel_id=channel_id,
        model_override=model or (style.model if style else None),
    )


class _ProgressSink:
    """把网关的进度回调节流（缺省 1s）写成 ``GenerationProgressed``。

    网关的回调是同步的（在事件循环里被调用）：每次放行的进度排成一个子任务，子任务自己开一个短写事务
    （子任务有自己的会话）。``drain()`` 在写终态之前等它们落定。
    """

    def __init__(
        self,
        *,
        generations: GenerationJobRepository,
        clock: Clock,
        collector: EventCollector,
        transaction: TransactionScope,
        job: GenerationJob,
        interval_s: float,
        monotonic: Callable[[], float],
    ) -> None:
        self.generations = generations
        self.clock = clock
        self.collector = collector
        self.transaction = transaction
        self.job = job
        self.interval_s = interval_s
        self.monotonic = monotonic
        self._last = float("-inf")
        self._pending: set[asyncio.Task[None]] = set()

    def __call__(self, p: Progress) -> None:
        now = self.monotonic()
        if now - self._last < self.interval_s:
            return
        self._last = now
        stage = str(p.stage)
        done = p.done or 0
        total = p.total or self.job.count
        task = asyncio.get_running_loop().create_task(self._write(stage, done, total))
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    async def _write(self, stage: str, done: int, total: int) -> None:
        try:
            async with self.transaction():
                j = await self.generations.get(self.job.id)
                if j is None or j.status != "running":
                    return
                await self.generations.update(j.progressed(self.clock.now(), stage=stage, done=done, total=total))
                self.collector.collect(
                    GenerationProgressed(
                        world_id=j.world_id, job_id=j.id, status="running", stage=stage, done=done, total=total
                    )
                )
            logger.debug("generation progress job=%s stage=%s %d/%d", self.job.id, stage, done, total)
        except Exception:  # noqa: BLE001 - 进度写入失败不影响生成
            logger.exception("failed to record generation progress job=%s", self.job.id)

    async def drain(self) -> None:
        if self._pending:
            await asyncio.gather(*list(self._pending), return_exceptions=True)


@dataclass(frozen=True, kw_only=True)
class _Started:
    """事务 1 的结果：已转 running 的作业 + 画风 + 画风参考图资产。"""

    job: GenerationJob
    style: StylePreset | None
    ref_assets: tuple[MediaAsset, ...]


@dataclass(frozen=True, kw_only=True)
class _Stored:
    """落盘后的一个产物。"""

    out: GeneratedBlob
    info: BlobInfo
    mime: str
    duration_ms: int | None


def _persist_output(
    blobs: BlobStore, image_probe: ImageProbe, data: bytes, mime: str, job_id: GenerationId
) -> BlobInfo:
    """去元数据（Pillow）+ 落盘（文件 IO）：阻塞，在线程里跑。"""
    if mime in IMAGE_MIMES:
        try:
            data = image_probe.strip_metadata(data)
        except Exception:  # noqa: BLE001
            logger.warning("strip_metadata failed for job=%s; storing as-is", job_id)
    return blobs.put(data, mime=mime)


class GenerationService(BaseService):
    """生成作业：报价 → 建作业 → 后台运行 → 产物落库 → 可选自动绑定。"""

    clock: Clock
    collector: EventCollector
    transaction: TransactionScope
    generations: GenerationJobRepository
    media_assets: MediaAssetRepository
    style_presets: StylePresetRepository
    worlds: WorldRepository
    gateway: MediaGateway
    quoter: MediaQuoteEstimator
    blobs: BlobStore
    image_probe: ImageProbe
    audio_probe: AudioProbe
    config: MediaConfig
    media_binding_service: MediaBindingService
    media_compose_service: MediaComposeService

    async def _job_or_404(self, job_id: GenerationId) -> GenerationJob:
        j = await self.generations.get(job_id)
        if j is None:
            raise NotFound("generation", job_id, "生成作业不存在")
        return j

    async def get_generation(self, job_id: GenerationId) -> GenerationJob:
        return await self._job_or_404(job_id)

    async def list_generations(
        self, world_id: WorldId, *, status: str | None = None, cursor: str | None = None, limit: int = 50
    ) -> Page[GenerationJob]:
        return await self.generations.list(world_id, status=status, cursor=cursor, limit=max(1, min(limit, 200)))

    async def quote_generation(
        self,
        *,
        world_id: WorldId,
        purpose: str,
        prompt: GenPrompt | Mapping[str, object] | None = None,
        options: Mapping[str, object] | None = None,
        count: int = 1,
        style_preset_id: StylePresetId | None = None,
        model: str | None = None,
    ) -> MediaQuote:
        """透传 ``mediagen.quote``（零模型调用），解析画风的钉定模型与缺省参数。"""
        _check_purpose(purpose)
        style = (
            await self.media_compose_service.resolve_style(world_id, style_preset_id)
            if purpose != "voice" or style_preset_id is not None
            else None
        )
        opts = merge_options(style, options)
        q = await self.quoter.quote(
            gen_types.purpose_value(purpose),
            opts,
            count,
            _quote_ctx(world_id, None, model, style),
            characters=len(GenPrompt.from_dict(prompt).text) if prompt is not None else None,
        )
        logger.info(
            "quote_generation world=%s purpose=%s count=%d model=%s",
            world_id,
            purpose,
            count,
            model or (style.model if style else None),
        )
        return q

    async def _check_active_limit(self, world_id: WorldId) -> None:
        active = await self.generations.active_count(world_id)
        if active >= self.config.max_active_generations:
            logger.warning("generation limit reached world=%s active=%d", world_id, active)
            raise PreconditionFailed(
                ErrorCode.E_RUN_ACTIVE,
                "这个世界已有生成作业在进行，请稍候",
                {"active": active, "limit": self.config.max_active_generations},
            )

    async def _check_bind_to(self, bt: BindTo | None, purpose: str, world_id: WorldId) -> None:
        """生成后自动绑定的目标须在本世界；画像不自动绑定。"""
        if bt is None or bt.target is None or not bt.slot:
            return
        if purpose == "portrait":
            raise ValidationError("画像不自动绑定：在结果里点选设为画像", {"bind_to": bt.to_dict()})
        if await self.media_binding_service.check_binding(None, bt.target, bt.slot) != world_id:
            raise ValidationError("绑定目标不在这个世界", {"bind_to": bt.to_dict()})

    async def create_generation(
        self,
        *,
        world_id: WorldId,
        purpose: str,
        prompt: GenPrompt | Mapping[str, object],
        draft: PromptDraft | Mapping[str, object] | None = None,
        style_preset_id: StylePresetId | None = None,
        model: str | None = None,
        options: Mapping[str, object] | None = None,
        count: int = 1,
        bind_to: BindTo | Mapping[str, object] | None = None,
        title_hint: str | None = None,
        generation_enabled: bool | None = None,
    ) -> GenerationJob:
        """校验策略与活动作业上限 → 报价快照 → 建 job(queued)。交给 server 的 TaskRunner 跑 ``run_generation``。"""
        logger.info("create_generation world=%s purpose=%s count=%s model=%s", world_id, purpose, count, model)
        enabled = self.config.generation_enabled if generation_enabled is None else generation_enabled
        if not enabled:
            logger.warning("generation disabled by policy world=%s", world_id)
            raise PreconditionFailed(ErrorCode.E_MEDIA_POLICY, "生成功能已在设置中关闭", {"world_id": world_id})
        checked_purpose = _check_purpose(purpose)
        if await self.worlds.get(world_id) is None:
            raise NotFound("world", world_id, "世界不存在")
        p = GenPrompt.from_dict(prompt)
        if not p.text.strip():
            raise ValidationError("描述不能为空")
        if count < 1 or count > self.config.max_count:
            raise ValidationError("张数超出范围", {"count": count, "max": self.config.max_count})
        await self._check_active_limit(world_id)
        style = (
            await self.media_compose_service.resolve_style(world_id, style_preset_id)
            if purpose != "voice" or style_preset_id is not None
            else None
        )
        d = PromptDraft.from_dict(draft) if isinstance(draft, Mapping) else draft
        if d is not None and d.text.strip() != p.text.strip():
            d = replace(d, user_edited=True)
        bt = BindTo.from_dict(bind_to)
        await self._check_bind_to(bt, purpose, world_id)
        opts = merge_options(style, options)
        job_id = new_generation_id()
        quoted = await self.quoter.quote(
            gen_types.purpose_value(purpose),
            opts,
            count,
            _quote_ctx(world_id, job_id, model, style, d, bt),
            characters=len(p.text),
        )
        quote = gen_types.as_plain_dict(quoted)
        now = self.clock.now()
        job = GenerationJob(
            id=job_id,
            world_id=world_id,
            purpose=checked_purpose,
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
        await self.generations.add(job)
        self.collector.collect(
            GenerationProgressed(world_id=world_id, job_id=job.id, status="queued", stage="queued", done=0, total=count)
        )
        logger.info("generation queued job=%s world=%s purpose=%s count=%d", job.id, world_id, purpose, count)
        return job

    async def create_voice_line_job(
        self,
        *,
        world_id: WorldId,
        channel_id: ChannelId,
        act_id: ActId,
        speaker_entity_id: EntityId | None,
        text: str,
        model: str | None,
        options: Mapping[str, object],
        title_hint: str,
    ) -> GenerationJob:
        """稿纸配音的一条作业（§4.9）：不走世界的活动作业上限（配音按剧本逐条串行），账本归因到剧本与幕。

        策略开关由排队时（``VoiceLineService.enqueue``）检查；这里只建 job(queued)，由调用方随后 ``run_generation``。
        """
        job_id = new_generation_id()
        draft = PromptDraft(
            text=text,
            sources=PromptSources(entity_ids=(speaker_entity_id,) if speaker_entity_id else (), act_id=act_id),
        )
        quoted = await self.quoter.quote(
            gen_types.purpose_value("voice"),
            dict(options),
            1,
            _quote_ctx(world_id, job_id, model, None, draft, None, channel_id),
            characters=len(text),
        )
        now = self.clock.now()
        job = GenerationJob(
            id=job_id,
            world_id=world_id,
            purpose="voice",
            prompt=GenPrompt(text=text),
            draft=draft,
            model=model or None,
            options=dict(options),
            count=1,
            status="queued",
            quote=gen_types.as_plain_dict(quoted),
            title_hint=title_hint[:20],
            channel_id=channel_id,
            origin="voice_line",
            created_at=now,
            updated_at=now,
        )
        await self.generations.add(job)
        logger.info("voice line job queued job=%s channel=%s act=%s chars=%d", job.id, channel_id, act_id, len(text))
        return job

    async def cancel_generation(self, job_id: GenerationId) -> GenerationJob:
        j = await self._job_or_404(job_id)
        if j.status == "cancelled":
            return j
        out = j.cancel(self.clock.now())
        await self.generations.update(out)
        self.collector.collect(GenerationCancelled(world_id=j.world_id, job_id=j.id))
        logger.info("generation cancelled job=%s (was %s)", job_id, j.status)
        return out

    async def recover_interrupted(self) -> list[GenerationId]:
        """进程启动时：``queued / running`` → ``failed(E_INTERRUPTED)``（§2.4）。"""
        out: list[GenerationId] = []
        now = self.clock.now()
        for j in await self.generations.active():
            await self.generations.update(
                j.fail(now, code=ErrorCode.E_INTERRUPTED.value, message="进程重启，作业已中断")
            )
            self.collector.collect(
                GenerationFailed(world_id=j.world_id, job_id=j.id, error_code=ErrorCode.E_INTERRUPTED.value)
            )
            out.append(j.id)
        if out:
            logger.warning("recovered %d interrupted generation job(s): %s", len(out), out)
        return out

    # ------------------------------------------------------------------ 运行
    async def _finish_failed(
        self,
        job_id: GenerationId,
        *,
        code: str,
        message: str,
        reason: str | None,
        cancelled: bool = False,
    ) -> GenerationJob | None:
        async with self.transaction():
            j = await self.generations.get(job_id)
            if j is None:
                logger.warning("generation job=%s vanished before it could be finished", job_id)
                return None
            if not j.active:
                logger.info("generation job=%s already %s; not overwriting", job_id, j.status)
                return j
            now = self.clock.now()
            if cancelled:
                out = j.cancel(now)
                self.collector.collect(GenerationCancelled(world_id=j.world_id, job_id=j.id))
            else:
                out = j.fail(now, code=code, message=message, reason=reason)
                self.collector.collect(GenerationFailed(world_id=j.world_id, job_id=j.id, error_code=code))
            await self.generations.update(out)
        logger.info("generation job=%s → %s (%s)", job_id, out.status, code)
        return out

    async def _start(self, job_id: GenerationId) -> _Started | GenerationJob:
        """短写事务：queued → running，顺便读画风与参考图。作业不是 queued 时原样返回（幂等）。"""
        async with self.transaction():
            job = await self.generations.get(job_id)
            if job is None:
                raise NotFound("generation", job_id, "生成作业不存在")
            if job.status != "queued":
                logger.info("run_generation skip job=%s status=%s", job_id, job.status)
                return job
            job = job.start(self.clock.now())
            await self.generations.update(job)
            self.collector.collect(
                GenerationProgressed(
                    world_id=job.world_id, job_id=job.id, status="running", stage="submitted", done=0, total=job.count
                )
            )
            style = await self.style_presets.get(job.style_preset_id) if job.style_preset_id else None
            if style is None and job.style_preset_id is None and job.purpose != "voice":
                style = await self.style_presets.default_for(job.world_id)
            refs = tuple(await self.media_assets.by_ids(style.reference_asset_ids)) if style else ()
        logger.info("generation started job=%s world=%s purpose=%s", job.id, job.world_id, job.purpose)
        return _Started(job=job, style=style, ref_assets=refs)

    async def _references(self, started: _Started, ctx: MediaCallContext) -> tuple[ReferenceInput, ...]:
        """画风参考图：只在模型支持 image_to_image 时读字节发送。"""
        job, ref_assets = started.job, started.ref_assets
        if not ref_assets or modality_of(job.purpose) != "image":
            return ()
        try:
            spec = self.gateway.resolve_model(gen_types.purpose_value(job.purpose), ctx)
            supports = "image_to_image" in set(spec.capabilities or ())
        except Exception as exc:  # noqa: BLE001 - 解析失败交给 generate 报错
            logger.warning("resolve_model failed for job=%s: %s", job.id, exc)
            supports = False
        if not supports:
            logger.info("model lacks image_to_image; %d style reference(s) not sent job=%s", len(ref_assets), job.id)
            return ()
        refs: list[ReferenceInput] = []
        for a in ref_assets:
            try:
                data = await asyncio.to_thread(self.blobs.read, BlobRef(a.blob_ref))
            except DomainError:
                logger.warning("style reference asset=%s content missing; skipped", a.id)
                continue
            refs.append(gen_types.make_reference(data=data, mime=a.mime, role="style"))
        logger.debug("job=%s sends %d style reference(s)", job.id, len(refs))
        return tuple(refs)

    async def _store_outputs(self, job: GenerationJob, outputs: tuple[GeneratedBlob, ...]) -> list[_Stored]:
        """blob 先于写事务落盘；事务失败则成为孤儿由 gc 回收。"""
        stored: list[_Stored] = []
        for i, out in enumerate(outputs):
            mime = sniff_mime(out.data)
            if mime is None:
                logger.warning(
                    "generation job=%s output %d has unsupported bytes (declared %s); skipped", job.id, i, out.mime
                )
                continue
            info = await asyncio.to_thread(_persist_output, self.blobs, self.image_probe, out.data, mime, job.id)
            duration_ms = out.duration_ms
            if mime in AUDIO_MIMES and duration_ms is None:
                try:
                    _, duration_ms = await asyncio.to_thread(self.audio_probe.probe, out.data)
                except Exception:  # noqa: BLE001 - Metadata failure must not discard an already delivered asset.
                    logger.warning("audio duration probe failed for job=%s output=%d", job.id, i, exc_info=True)
            stored.append(_Stored(out=out, info=info, mime=mime, duration_ms=duration_ms))
        logger.debug("generation job=%s stored %d of %d output(s)", job.id, len(stored), len(outputs))
        return stored

    async def run_generation(
        self,
        *,
        job_id: GenerationId,
        timeout_s: float | None = None,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> GenerationJob | None:
        """后台运行一个作业。对 ``status ≠ queued`` 的作业直接返回（幂等）。不得在写事务内调用。"""
        if write_transaction.get():
            raise RuntimeError("run_generation must not be called inside a write transaction (it calls the model)")
        started = await self._start(job_id)
        if isinstance(started, GenerationJob):
            return started
        job, style = started.job, started.style
        model_override = job.model or (style.model if style else None)
        ctx = _quote_ctx(job.world_id, job.id, job.model, style, job.draft, job.bind_to, job.channel_id)
        req = gen_types.make_request(
            purpose=job.purpose,
            prompt=gen_types.make_prompt(
                text=job.prompt.text,
                negative=job.prompt.negative or (style.negative if style else None),
                seed=job.prompt.seed,
            ),
            options=merge_options(style, job.options),
            count=job.count,
            references=await self._references(started, ctx),
            ctx=ctx,
        )

        # 事务外：调模型
        sink = _ProgressSink(
            generations=self.generations,
            clock=self.clock,
            collector=self.collector,
            transaction=self.transaction,
            job=job,
            interval_s=self.config.progress_interval_s,
            monotonic=monotonic,
        )
        try:
            res = await self.gateway.generate(req, on_progress=sink, timeout_s=timeout_s)
        except DomainError as e:
            await sink.drain()
            logger.warning("generation job=%s failed: %s %s", job.id, e.code, e.message)
            reason = e.details.get("reason")
            return await self._finish_failed(
                job.id,
                code=e.code.value,
                message=e.message,
                reason=str(reason) if reason is not None else None,
                cancelled=e.code == ErrorCode.E_CANCELLED,
            )
        except asyncio.CancelledError:
            logger.warning("generation job=%s task cancelled; marking job cancelled", job.id)
            await asyncio.shield(
                self._finish_failed(
                    job.id,
                    code=ErrorCode.E_CANCELLED.value,
                    message="已取消",
                    reason=None,
                    cancelled=True,
                )
            )
            raise
        except Exception as e:  # noqa: BLE001
            await sink.drain()
            logger.exception("generation job=%s crashed", job.id)
            return await self._finish_failed(
                job.id,
                code=ErrorCode.E_INTERNAL.value,
                message=str(e) or "生成失败",
                reason=type(e).__name__,
            )
        await sink.drain()

        usage = gen_types.as_plain_dict(res.usage)
        outputs = tuple(res.outputs or ())
        model_name = res.usage.model or model_override
        provider = model_name.split(":", 1)[0] if model_name and ":" in model_name else None
        stored = await self._store_outputs(job, outputs)
        if not stored:
            return await self._finish_failed(
                job.id,
                code=ErrorCode.E_PROVIDER_REJECTED.value,
                message="对方没有返回可用的结果",
                reason="content_policy" if outputs == () else "format",
            )
        filtered = int(getattr(res, "filtered", 0) or 0) or max(0, job.count - len(stored))
        snap = PromptSnapshot(
            text=job.prompt.text,
            negative=req.prompt.negative,
            seed=job.prompt.seed,
            style_preset_name=style.name if style else None,
        )
        if usage is not None and filtered:
            usage = {**usage, "filtered": filtered}
        return await self._commit_outputs(job, stored, snap=snap, model_name=model_name, provider=provider, usage=usage)

    async def _commit_outputs(
        self,
        job: GenerationJob,
        stored: list[_Stored],
        *,
        snap: PromptSnapshot,
        model_name: str | None,
        provider: str | None,
        usage: dict[str, JsonValue] | None,
    ) -> GenerationJob | None:
        """事务 3：全部产物 + 作业终态。作业已被取消 / 删除时丢弃产物（blob 留给 gc）。"""
        async with self.transaction():
            cur = await self.generations.get(job.id)
            if cur is None or cur.status != "running":
                logger.info(
                    "generation job=%s is %s after model returned; discarding %d output(s)",
                    job.id,
                    cur.status if cur else "missing",
                    len(stored),
                )
                return cur
            now = self.clock.now()
            asset_ids: list[MediaAssetId] = []
            for i, st in enumerate(stored):
                seed = st.out.seed
                a = MediaAsset(
                    id=new_media_asset_id(),
                    world_id=job.world_id,
                    kind=modality_of(job.purpose),
                    role=job.purpose,
                    blob_ref=st.info.ref,
                    mime=st.mime,
                    size_bytes=st.info.size_bytes,
                    width=st.out.width,
                    height=st.out.height,
                    duration_ms=st.duration_ms,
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
                await self.media_assets.add(a)
                self.collector.collect(MediaAssetCreated(world_id=job.world_id, asset_id=a.id))
                asset_ids.append(a.id)
            bt = cur.bind_to
            if bt and bt.target and bt.slot and len(asset_ids) == 1 and job.purpose != "portrait":
                try:
                    await self.media_binding_service.bind(asset_id=asset_ids[0], target=bt.target, slot=bt.slot)
                except DomainError as e:
                    logger.warning("auto-bind failed job=%s target=%s slot=%s: %s", job.id, bt.target, bt.slot, e.code)
            elif bt and len(asset_ids) > 1:
                logger.info("job=%s produced %d outputs; auto-bind skipped (user picks)", job.id, len(asset_ids))
            done = cur.succeed(now, output_asset_ids=tuple(asset_ids), usage=usage)
            await self.generations.update(done)
            self.collector.collect(GenerationSucceeded(world_id=job.world_id, job_id=job.id))
        logger.info("generation succeeded job=%s assets=%s", job.id, asset_ids)
        return done


__all__ = ["GenerationService"]
