"""生成媒体网关（18-mediagen.md §4.4）：异步管线 + 适配器工厂（``_providers`` 只在这里被构造）。

与文本网关共用 ``llm_call_count``、账本表（``llm.UsageLedger``，``modality=image|audio``）、``SecretsStore``、
``ProviderLimiter`` 与重试原语。网关不落盘、不建资产。

全异步：适配器走 ``httpx.AsyncClient``，轮询用 ``asyncio.sleep``，Pillow 在线程里。模型调用不得发生在写事务里
（CONVENTIONS §3）；账本自己开一笔短事务（``UsageLedger(repos, transaction)``）。
"""

from __future__ import annotations

import asyncio
import logging
import math
import os
import random
import threading
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any, Literal, TypeVar

import httpx
from fireside_kernel.clock import Clock
from fireside_kernel.context import trace_id as trace_id_var
from fireside_kernel.context import write_transaction
from fireside_kernel.errors import DomainError, ErrorCode, ProviderError, ValidationError
from fireside_kernel.ids import new_usage_id
from fireside_kernel.repositories import TransactionScope
from fireside_llm import counters
from fireside_llm.errors import ProviderFailure, ProviderTransient, to_domain_error
from fireside_llm.ledger import UsageLedger
from fireside_llm.limiter import ProviderLimiter
from fireside_llm.ports import LlmRepos
from fireside_llm.retry import RetryPolicy, Sleep, default_sleep, delay_for, pause, retry_schedule
from fireside_llm.secrets import SecretsStore
from fireside_llm.testing import TestProviderControl
from fireside_llm.types import UsageRecord

from fireside_mediagen._providers.base import (
    AdapterOutput,
    MediaAdapter,
    MediaGenerationCancelled,
    MediaResponseRejected,
    ProgressFn,
    sniff_mime,
)
from fireside_mediagen._providers.comfyui import ComfyUIAdapter, comfy_provider_name
from fireside_mediagen._providers.elevenlabs import ElevenLabsAdapter
from fireside_mediagen._providers.openai_images import OpenAIImagesAdapter
from fireside_mediagen._providers.openrouter import OpenRouterAdapter
from fireside_mediagen._providers.replicate import ReplicateAdapter
from fireside_mediagen._providers.stability import StabilityAdapter
from fireside_mediagen._providers.test import MediaTestAdapter
from fireside_mediagen.config import MediagenConfig
from fireside_mediagen.models.catalog import MediaModelCatalog
from fireside_mediagen.models.spec import MediaModelSpec
from fireside_mediagen.options import validate_options
from fireside_mediagen.purposes import (
    LEDGER_MODALITY,
    LEDGER_PURPOSE,
    LEDGER_UNIT,
    MODALITY_OF,
    MediaPurpose,
    Modality,
    as_media_purpose,
)
from fireside_mediagen.quote import MediaQuoteEstimator
from fireside_mediagen.routing import MediaRouter, MediaRoutingPolicy
from fireside_mediagen.settings import MediaProviderSettingsService
from fireside_mediagen.testing import MediaTestControl
from fireside_mediagen.types import (
    GeneratedBlob,
    GenerationRequest,
    GenerationResult,
    MediaCallContext,
    MediaQuote,
    MediaUsage,
    Progress,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")

Outcome = Literal["ok", "failed", "cancelled"]


def ensure_outside_write_transaction(what: str) -> None:
    """生成调用（几十秒到几分钟）不得发生在写事务里：写事务持有 SQLite 写锁（CONVENTIONS §3）。"""
    if write_transaction.get():
        logger.error("media generation (%s) attempted inside a write transaction", what)
        raise RuntimeError(f"model call ({what}) inside a write transaction; precompute it before @transaction")


def key_name_for(provider: str) -> str:
    """生成提供方 → SecretsStore 中的密钥名（openai_images 与 llm 的 openai 共用一把）。"""
    return provider


class MediaAdapterRegistry:
    def __init__(
        self,
        config: MediagenConfig,
        secrets: SecretsStore,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Sleep = default_sleep,
    ) -> None:
        self.config = config
        self.secrets = secrets
        self.transport = transport
        self.sleep = sleep
        from fireside_mediagen.providers import MediaProviderContext, discover_media_provider_plugins

        self.plugin_context = MediaProviderContext(config=config, secrets=secrets, transport=transport, sleep=sleep)
        self.plugins = discover_media_provider_plugins() if config.load_entry_points else {}
        self._adapters: dict[str, MediaAdapter] = {}
        self._lock = threading.Lock()
        self._closing: set[asyncio.Task[None]] = set()

    def providers(self) -> list[str]:
        return [
            "test",
            "openai",
            "openrouter",
            "stability",
            "replicate",
            "elevenlabs",
            *(comfy_provider_name(c.name) for c in self.config.providers.comfyui),
            *self.plugins,
        ]

    def has_key(self, provider: str) -> bool:
        plugin = self.plugins.get(provider)
        return (plugin is not None and not plugin.requires_key) or self.secrets.has(provider)

    def workflows_dir(self, ep_dir: str | None) -> Path:
        return Path(ep_dir).expanduser() if ep_dir else self.secrets.home / "comfyui"

    def _build(self, provider: str) -> MediaAdapter | None:
        p = self.config.providers
        poll = self.config.limits.poll_interval_s
        if provider == "test":
            return MediaTestAdapter()
        if provider == "openai":
            return OpenAIImagesAdapter(p.openai, lambda: self.secrets.get("openai"), transport=self.transport)
        if provider == "openrouter":
            return OpenRouterAdapter(p.openrouter, lambda: self.secrets.get("openrouter"), transport=self.transport)
        if provider == "stability":
            return StabilityAdapter(p.stability, lambda: self.secrets.get("stability"), transport=self.transport)
        if provider == "replicate":
            return ReplicateAdapter(
                p.replicate,
                lambda: self.secrets.get("replicate"),
                transport=self.transport,
                sleep=self.sleep,
                poll_interval_s=poll,
            )
        if provider == "elevenlabs":
            return ElevenLabsAdapter(p.elevenlabs, lambda: self.secrets.get("elevenlabs"), transport=self.transport)
        if provider.startswith("comfyui:"):
            name = provider.partition(":")[2]
            for ep in p.comfyui:
                if ep.name == name:
                    return ComfyUIAdapter(
                        ep,
                        self.workflows_dir(ep.workflows_dir),
                        transport=self.transport,
                        sleep=self.sleep,
                        poll_interval_s=poll,
                    )
        plugin = self.plugins.get(provider)
        return plugin.adapter_factory(self.plugin_context) if plugin is not None else None

    def __call__(self, provider: str) -> MediaAdapter | None:
        with self._lock:
            adapter = self._adapters.get(provider)
            if adapter is None:
                adapter = self._build(provider)
                if adapter is not None:
                    self._adapters[provider] = adapter
                    logger.debug("media adapter constructed for provider %s", provider)
            return adapter

    def _pop(self, provider: str | None) -> list[tuple[str, MediaAdapter]]:
        with self._lock:
            names = [provider] if provider else list(self._adapters)
            popped = [(n, a) for n in names if (a := self._adapters.pop(n, None)) is not None]
        return popped

    def invalidate(self, provider: str | None = None) -> None:
        """丢弃适配器（下次用时按新配置重建）。在事件循环里调用时，旧客户端的关闭排进循环；否则交给 GC。"""
        popped = self._pop(provider)
        if not popped:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            logger.debug("no running loop; %d media adapter(s) dropped without aclose", len(popped))
            return
        for name, adapter in popped:
            task = loop.create_task(self._close_one(name, adapter))
            self._closing.add(task)
            task.add_done_callback(self._closing.discard)

    @staticmethod
    async def _close_one(name: str, adapter: MediaAdapter) -> None:
        try:
            await adapter.aclose()
            logger.debug("media adapter %s closed", name)
        except Exception:  # noqa: BLE001
            logger.debug("media adapter close failed for %s", name)

    async def aclose(self) -> None:
        for name, adapter in self._pop(None):
            await self._close_one(name, adapter)

    def close(self) -> None:
        self.invalidate()


class MediaGateway:
    """唯一一条通往图像 / 音频生成提供方的路。全异步；每提供方并发受 ``ProviderLimiter``（异步信号量）约束。"""

    def __init__(
        self,
        config: MediagenConfig,
        *,
        repos: LlmRepos,
        transaction: TransactionScope,
        clock: Clock,
        secrets: SecretsStore,
        adapters: MediaAdapterRegistry,
        catalog: MediaModelCatalog,
        router: MediaRouter,
        ledger: UsageLedger,
        sleep: Sleep = default_sleep,
        rng: random.Random | None = None,
    ) -> None:
        self.config = config
        self.repos = repos
        self.transaction = transaction
        self.clock = clock
        self.secrets = secrets
        self.adapters = adapters
        self.catalog = catalog
        self.router = router
        self.ledger = ledger
        self.sleep = sleep
        self.rng = rng or random.Random()  # noqa: S311 - 退避抖动，不涉密码学
        self.retry_policy = RetryPolicy(**config.retry.model_dump())
        limits = {
            "openai": config.providers.openai.max_concurrency,
            "openrouter": config.providers.openrouter.max_concurrency,
            "stability": config.providers.stability.max_concurrency,
            "replicate": config.providers.replicate.max_concurrency,
            "elevenlabs": config.providers.elevenlabs.max_concurrency,
        }
        limits.update({comfy_provider_name(c.name): c.max_concurrency for c in config.providers.comfyui})
        self.limiter = ProviderLimiter(config.limits.per_provider_concurrency, {k: v for k, v in limits.items() if v})
        self.quoter = MediaQuoteEstimator(router)
        self.settings = MediaProviderSettingsService(config, secrets=secrets, catalog=catalog, adapters=adapters)

    # ------------------------------------------------------------ 公共 API
    def resolve_model(self, purpose: MediaPurpose | str, ctx: MediaCallContext) -> MediaModelSpec:
        """纯计算（不打网络），同步。"""
        return self.router.resolve(purpose, ctx)

    def validate_options(self, spec: MediaModelSpec, options: Mapping[str, Any]) -> dict[str, Any]:
        return validate_options(spec, options)

    async def quote(
        self,
        purpose: MediaPurpose | str,
        options: Mapping[str, Any],
        count: int,
        ctx: MediaCallContext,
        *,
        characters: int | None = None,
    ) -> MediaQuote:
        """零模型调用的纯计算；异步只为与文本网关的 ``quote`` 对齐。"""
        return self.quoter.quote(purpose, options, count, ctx, characters=characters)

    async def generate(
        self, req: GenerationRequest, on_progress: ProgressFn | None = None, *, timeout_s: float | None = None
    ) -> GenerationResult:
        """一次逻辑生成调用 = 账本一条（成败都记）。不得在写事务内调用。"""
        ensure_outside_write_transaction(f"media:{req.purpose}")
        n = counters.bump()  # a. 与文本调用共用计数器
        TestProviderControl.check_allowed()
        MediaTestControl.check_allowed()
        purpose = as_media_purpose(req.purpose)
        ctx = req.ctx
        spec = self.router.resolve(purpose, ctx)  # b.
        modality = MODALITY_OF[purpose]
        req2, opts = self._prepare(req, purpose, spec, modality)  # c.
        count = req2.count
        timeout = timeout_s or (
            self.config.limits.image_timeout_s if modality == Modality.image else self.config.limits.audio_timeout_s
        )
        adapter = self._adapter(spec.provider)
        logger.info(
            "media generate #%d purpose=%s model=%s count=%d job=%s world=%s",
            n,
            purpose,
            spec.id,
            count,
            ctx.job_id,
            ctx.world_id,
        )
        progress = on_progress or (lambda _p: None)
        progress(Progress(stage="queued", done=0, total=count))
        outcome: Outcome = "failed"
        blobs: list[GeneratedBlob] = []
        produced: list[GeneratedBlob] = []  # 提供方实际交付的（计费依据，即使随后因格式不符而失败）
        filtered = 0
        actual_cost: int | None = None
        t0 = time.monotonic()
        try:
            async with self.limiter.slot(spec.provider):  # d.
                out: AdapterOutput = await self._run_with_retry(
                    lambda: adapter.generate(spec, req2, opts, count, progress, timeout)
                )
            produced = list(out.blobs)
            actual_cost = out.cost_usd_micros
            blobs, filtered = self._check_outputs(out, spec, modality, count, ctx)
            outcome = "ok"
        except ProviderFailure as exc:
            if isinstance(exc, MediaResponseRejected):
                actual_cost = exc.cost_usd_micros
                if exc.output is not None:
                    produced = list(exc.output.blobs)
            logger.warning("media generate #%d failed: %s", n, exc)
            raise to_domain_error(exc, model=spec.id, modality=modality.value) from exc
        except DomainError as exc:
            if exc.code in (ErrorCode.E_CANCELLED, ErrorCode.E_INTERRUPTED):
                outcome = "cancelled"
                logger.info("media generate #%d cancelled", n)
            raise
        except BaseException as exc:
            if isinstance(exc, MediaGenerationCancelled):
                produced = list(exc.output.blobs)
                actual_cost = exc.output.cost_usd_micros
            if not isinstance(exc, Exception):
                outcome = "cancelled"
                logger.info("media generate #%d interrupted (%s)", n, type(exc).__name__)
            raise
        finally:
            latency_ms = int((time.monotonic() - t0) * 1000)
            usage = self._usage(spec, opts, produced, req2.prompt.text, latency_ms, actual_cost=actual_cost)
            await self.ledger.safe_record(self._record(spec, modality, outcome, usage, latency_ms, ctx))
        logger.info(
            "media generate #%d done: %d output(s), units=%d cost=%d", n, len(blobs), usage.units, usage.cost_usd_micros
        )
        return GenerationResult(outputs=tuple(blobs), usage=usage, filtered=filtered)

    # ------------------------------------------------------------ 内部
    def _prepare(
        self, req: GenerationRequest, purpose: MediaPurpose, spec: MediaModelSpec, modality: Modality
    ) -> tuple[GenerationRequest, dict[str, Any]]:
        if spec.modality != modality:
            raise ValidationError("所选服务不能用于这个用途", {"reason": "modality_mismatch", "model": spec.id})
        opts = validate_options(spec, req.options)
        count = max(1, min(req.count, spec.max_count))
        if count != req.count:
            logger.warning("requested count %d clipped to %d for %s", req.count, count, spec.id)
        prompt = req.prompt
        if req.references:
            if "image_to_image" not in spec.capabilities:
                raise ValidationError("所选服务不支持参考图", {"reason": "references_unsupported", "model": spec.id})
            limit = int(self.config.limits.max_reference_mb * 1024 * 1024)
            if any(len(r.data) > limit for r in req.references):
                raise ValidationError(
                    "参考图太大", {"reason": "reference_too_large", "max_mb": self.config.limits.max_reference_mb}
                )
        if prompt.negative and "negative_prompt" not in spec.capabilities:
            logger.warning("model %s does not support negative prompts; dropped", spec.id)
            prompt = replace(prompt, negative=None)
        if prompt.seed is not None and spec.capabilities and "seed" not in spec.capabilities:
            logger.debug("model %s does not support seeds; dropped", spec.id)
            prompt = replace(prompt, seed=None)
        return replace(req, purpose=purpose, prompt=prompt, options=opts, count=count), opts

    def _adapter(self, provider: str) -> MediaAdapter:
        adapter = self.adapters(provider)
        if adapter is None:
            raise ProviderError(
                ErrorCode.E_PROVIDER_UNAVAILABLE,
                f"未配置的生成提供方：{provider}",
                provider=provider,
                reason="unknown_provider",
            )
        return adapter

    @staticmethod
    def _check_outputs(
        out: AdapterOutput, spec: MediaModelSpec, modality: Modality, count: int, ctx: MediaCallContext
    ) -> tuple[list[GeneratedBlob], int]:
        """按魔数复核每个产物的 mime；部分被过滤时把数量记进 provider_meta。"""
        blobs: list[GeneratedBlob] = []
        for b in out.blobs:
            sniffed = sniff_mime(b.data)
            if sniffed is None or sniffed.split("/")[0] != modality.value:
                logger.warning("media output of %s has unrecognised format (declared %s)", spec.id, b.mime)
                raise DomainError(
                    ErrorCode.E_MEDIA_UNSUPPORTED,
                    "生成结果的格式无法识别",
                    {"declared": b.mime, "sniffed": sniffed, "model": spec.id},
                )
            blobs.append(b if sniffed == b.mime else replace(b, mime=sniffed))
        filtered = out.filtered
        if filtered:
            blobs = [replace(b, provider_meta={**b.provider_meta, "filtered": filtered}) for b in blobs]
            logger.warning("provider filtered %d of %d output(s) for job %s", filtered, count, ctx.job_id)
        return blobs, filtered

    def _record(
        self,
        spec: MediaModelSpec,
        modality: Modality,
        outcome: Outcome,
        usage: MediaUsage,
        latency_ms: int,
        ctx: MediaCallContext,
    ) -> UsageRecord:
        return UsageRecord(
            id=new_usage_id(),
            ts=self.clock.now(),
            purpose=LEDGER_PURPOSE[modality],
            provider=spec.provider,
            model=spec.id,
            outcome=outcome,
            modality=LEDGER_MODALITY[modality],
            tokens_in=0,
            tokens_out=0,
            units=usage.units,
            unit_kind=LEDGER_UNIT[usage.unit],
            cost_usd_micros=usage.cost_usd_micros,
            cost_unknown=usage.cost_unknown,
            latency_ms=latency_ms,
            world_id=ctx.world_id,
            channel_id=ctx.channel_id,
            act_id=ctx.act_id,
            job_id=ctx.job_id,
            trace_id=ctx.trace_id or trace_id_var.get(),
        )

    def _usage(
        self,
        spec: MediaModelSpec,
        opts: Mapping[str, Any],
        blobs: list[GeneratedBlob],
        text: str,
        latency_ms: int,
        *,
        actual_cost: int | None = None,
    ) -> MediaUsage:
        produced = len(blobs)
        duration = None
        if spec.price.unit.value == "second":
            known = [b.duration_ms for b in blobs if b.duration_ms]
            duration = (sum(known) / 1000 / max(1, len(known))) if known else float(opts.get("duration_s") or 0)
        units = spec.price.units(produced, duration, len(text)) if produced else 0
        if spec.free:
            cost, unknown = 0, False
        elif actual_cost is not None:
            cost, unknown = actual_cost, False
        else:
            est = spec.price.estimate(opts, produced, duration, len(text)) if produced else 0
            cost, unknown = (est or 0), est is None
        return MediaUsage(
            units=units,
            unit=spec.price.unit,
            cost_usd_micros=math.ceil(cost),
            cost_unknown=unknown,
            model=spec.id,
            latency_ms=latency_ms,
        )

    async def _run_with_retry(self, fn: Callable[[], Awaitable[T]]) -> T:
        """Transient 错误按指数退避重试；429 遵守 retry-after（有上限）。等待经 ``pause``（异步）。"""
        schedule = retry_schedule(self.retry_policy, self.rng)
        attempt = 0
        while True:
            try:
                return await fn()
            except ProviderTransient as exc:
                scheduled = next(schedule, None)
                if scheduled is None:
                    logger.warning("media: giving up after %d retries: %s", attempt, exc)
                    raise
                delay = delay_for(self.retry_policy, scheduled, exc.retry_after_s)
                attempt += 1
                logger.warning(
                    "media: transient error (%s, status=%s); retry %d/%d in %.2fs",
                    exc.provider,
                    exc.status,
                    attempt,
                    self.retry_policy.max_retries,
                    delay,
                )
                await pause(self.sleep, delay)

    async def aclose(self) -> None:
        await self.adapters.aclose()

    def close(self) -> None:
        self.adapters.close()


def build_media_gateway(
    config: MediagenConfig,
    *,
    repos: LlmRepos,
    transaction: TransactionScope,
    clock: Clock,
    secrets: SecretsStore,
    transport: httpx.AsyncBaseTransport | None = None,
    sleep: Sleep | None = None,
    rng: random.Random | None = None,
) -> MediaGateway:
    """组合根入口（与 ``fireside_llm.build_gateway`` 对称）。

    ``FIRESIDE_MODEL=test`` 在 ``mediagen.model`` 未设置时启用 test 模式。

    构造时登记 ComfyUI 模板（只读本地小文件，不打网络）；可用性探测在 ``await gw.catalog.refresh_availability()``。
    """
    env_model = os.environ.get("FIRESIDE_MODEL")
    if env_model and not config.model and env_model.strip().lower() == "test":
        logger.info("FIRESIDE_MODEL=test applied to mediagen.model")
        config = config.model_copy(update={"model": "test"})
    sl = sleep or default_sleep
    adapters = MediaAdapterRegistry(config, secrets, transport=transport, sleep=sl)
    catalog = MediaModelCatalog(
        config.models,
        adapter_for=adapters,
        has_key=adapters.has_key,
        key_name_for=key_name_for,
        clock=clock,
        ttl_s=config.limits.availability_ttl_s,
    )
    for ep in config.providers.comfyui:
        catalog.discover(comfy_provider_name(ep.name))
    for name in adapters.plugins:
        try:
            adapter = adapters(name)
            specs: list[MediaModelSpec] = adapter.list_models() if adapter is not None else []
            if any(spec.provider != name or not spec.id.startswith(f"{name}:") for spec in specs):
                raise ValueError("插件模型必须使用自己的提供方和名称前缀")
            for spec in specs:
                catalog.register(spec)
        except Exception:  # noqa: BLE001 - 插件目录/构造失败不影响内建提供方
            logger.exception("media plugin model discovery failed: %s", name)
    router = MediaRouter(MediaRoutingPolicy.from_config(config), catalog)
    gw = MediaGateway(
        config,
        repos=repos,
        transaction=transaction,
        clock=clock,
        secrets=secrets,
        adapters=adapters,
        catalog=catalog,
        router=router,
        ledger=UsageLedger(repos, transaction),
        sleep=sl,
        rng=rng,
    )
    logger.info(
        "media gateway built: model=%s prefer_local=%s comfyui_endpoints=%d",
        config.model,
        config.routing.prefer_local,
        len(config.providers.comfyui),
    )
    return gw


__all__ = ["MediaAdapterRegistry", "MediaGateway", "build_media_gateway", "ensure_outside_write_transaction"]
