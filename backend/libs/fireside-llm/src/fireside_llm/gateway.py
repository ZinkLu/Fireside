"""模型网关（02-llm.md §4.4）：同步调用管线 + 适配器工厂（``_providers`` 只在这里被构造）。"""

from __future__ import annotations

import json
import logging
import os
import random
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, TypeVar

import httpx
from fireside_kernel.clock import Clock, iso
from fireside_kernel.context import trace_id as trace_id_var
from fireside_kernel.errors import DomainError, ErrorCode, ProviderError, ValidationError
from fireside_kernel.ids import new_usage_id
from fireside_kernel.money import cost_from_tokens
from pydantic import BaseModel

from fireside_llm import counters
from fireside_llm._providers.anthropic import AnthropicAdapter
from fireside_llm._providers.base import CompletionRequest
from fireside_llm._providers.openai import OpenAIAdapter
from fireside_llm._providers.openai_compatible import OpenAICompatibleAdapter, compatible_provider_name
from fireside_llm._providers.test import TestAdapter
from fireside_llm.config import LlmConfig
from fireside_llm.embedding import EmbeddingService
from fireside_llm.errors import ProviderFailure, ProviderTransient, to_domain_error
from fireside_llm.ledger import UsageLedger
from fireside_llm.limiter import ProviderLimiter
from fireside_llm.models.catalog import ModelCatalog
from fireside_llm.models.spec import ModelSpec
from fireside_llm.models.tokens import estimate_messages_tokens, estimate_tokens
from fireside_llm.purposes import MEDIA_PURPOSES, Purpose, as_purpose
from fireside_llm.quote import QuoteEstimator
from fireside_llm.retry import RetryPolicy, Sleep, default_sleep, delay_for, retry_schedule
from fireside_llm.routing import Router, RoutingPolicy
from fireside_llm.secrets import SecretsStore
from fireside_llm.settings import ProviderSettingsService
from fireside_llm.structured import json_schema_of, repair_message, schema_instruction, schema_name_of, validate_output
from fireside_llm.testing import TestProviderControl
from fireside_llm.types import CallContext, Message, Quote, QuotePlan, Usage, UsageRecord

logger = logging.getLogger(__name__)

T = TypeVar("T")


# ---------------------------------------------------------------- 适配器工厂
class AdapterRegistry:
    """provider name → adapter（懒构造、可失效重建）。"""

    def __init__(self, config: LlmConfig, secrets: SecretsStore, *, transport: httpx.BaseTransport | None = None):
        self.config = config
        self.secrets = secrets
        self.transport = transport
        self._adapters: dict[str, Any] = {}
        self._lock = threading.Lock()

    def providers(self) -> list[str]:
        return [
            "anthropic",
            "openai",
            "test",
            *(compatible_provider_name(c.name) for c in self.config.providers.compatible),
        ]

    def _build(self, provider: str) -> Any:
        if provider == "test":
            return TestAdapter()
        if provider == "anthropic":
            return AnthropicAdapter(
                self.config.providers.anthropic, lambda: self.secrets.get("anthropic"), transport=self.transport
            )
        if provider == "openai":
            return OpenAIAdapter(
                self.config.providers.openai, lambda: self.secrets.get("openai"), transport=self.transport
            )
        if provider.startswith("openai_compatible:"):
            name = provider.partition(":")[2]
            for ep in self.config.providers.compatible:
                if ep.name == name:
                    return OpenAICompatibleAdapter(ep, lambda n=name: self.secrets.get(n), transport=self.transport)
        return None

    def __call__(self, provider: str) -> Any:
        with self._lock:
            adapter = self._adapters.get(provider)
            if adapter is None:
                adapter = self._build(provider)
                if adapter is not None:
                    self._adapters[provider] = adapter
                    logger.debug("adapter constructed for provider %s", provider)
            return adapter

    def invalidate(self, provider: str | None = None) -> None:
        with self._lock:
            names = [provider] if provider else list(self._adapters)
            for n in names:
                a = self._adapters.pop(n, None)
                if a is not None:
                    try:
                        a.close()
                    except Exception:  # noqa: BLE001
                        logger.debug("adapter close failed for %s", n)

    def close(self) -> None:
        self.invalidate()


# ---------------------------------------------------------------- 网关
class Gateway:
    """唯一一条通往语言模型的路。同步；线程安全（每提供方并发受 ``ProviderLimiter`` 约束）。"""

    def __init__(
        self,
        config: LlmConfig,
        *,
        uow_factory: Callable[..., Any],
        clock: Clock,
        secrets: SecretsStore,
        adapters: AdapterRegistry,
        catalog: ModelCatalog,
        router: Router,
        ledger: UsageLedger,
        sleep: Sleep = default_sleep,
        rng: random.Random | None = None,
    ) -> None:
        self.config = config
        self.uow_factory = uow_factory
        self.clock = clock
        self.secrets = secrets
        self.adapters = adapters
        self.catalog = catalog
        self.router = router
        self.ledger = ledger
        self.sleep = sleep
        self.rng = rng or random.Random()
        self.retry_policy = RetryPolicy(**config.retry.model_dump())
        per_provider = {
            "anthropic": config.providers.anthropic.max_concurrency,
            "openai": config.providers.openai.max_concurrency,
        }
        per_provider.update({compatible_provider_name(c.name): c.max_concurrency for c in config.providers.compatible})
        self.limiter = ProviderLimiter(
            config.limits.per_provider_concurrency, {k: v for k, v in per_provider.items() if v}
        )
        self.quoter = QuoteEstimator(router, ledger)
        self.embeddings = EmbeddingService(
            router=router,
            adapter_for=self._adapter,
            limiter=self.limiter,
            run_with_retry=self._run_with_retry,
            ledger=ledger,
            uow_factory=uow_factory,
            clock=clock,
            batch_size=config.limits.embed_batch_size,
            timeout_s=config.limits.default_timeout_s,
        )
        self.settings = ProviderSettingsService(config, secrets=secrets, catalog=catalog, adapters=adapters)

    # ------------------------------------------------------------ 公共 API
    def resolve_model(self, purpose: Purpose | str, ctx: CallContext) -> ModelSpec:
        return self.router.resolve(purpose, ctx)

    def estimate_tokens(self, text: str, model_id: str | None = None) -> int:
        return estimate_tokens(text, model_id)

    def quote(self, plan: QuotePlan, ctx: CallContext) -> Quote:
        return self.quoter.quote(plan, ctx)

    def embed(self, texts: Sequence[str], *, ctx: CallContext) -> list[list[float]]:
        return self.embeddings.embed(texts, ctx=ctx)

    def call(
        self,
        purpose: Purpose | str,
        messages: Sequence[Message],
        *,
        ctx: CallContext,
        output_schema: type[BaseModel] | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        timeout_s: float | None = None,
    ) -> tuple[Any, Usage]:
        n = counters.bump()  # a. 无论成败都计数
        p = as_purpose(purpose)
        if p in MEDIA_PURPOSES or p == Purpose.embed:
            raise ValidationError(
                f"用途 {p.value} 不经文本网关", {"reason": "purpose_not_supported", "purpose": p.value}
            )
        TestProviderControl.check_allowed()
        spec = self.router.resolve(p, ctx)  # b.
        msgs = tuple(messages)
        out_tokens = max_tokens or min(
            spec.max_output_tokens or self.config.limits.default_max_output_tokens,
            self.config.limits.default_max_output_tokens,
        )
        js = json_schema_of(output_schema) if output_schema is not None else None
        native = js is not None and bool({"json_schema", "tools"} & spec.capabilities)
        if js is not None and not native:
            msgs = (*msgs, Message("system", schema_instruction(js)))
        # c. 上下文超窗兜底
        est_in = estimate_messages_tokens(msgs, spec.id) + (estimate_tokens(json.dumps(js)) if native and js else 0)
        if est_in + out_tokens > spec.context_window:
            logger.warning(
                "context overflow purpose=%s model=%s est_in=%d out=%d window=%d",
                p,
                spec.id,
                est_in,
                out_tokens,
                spec.context_window,
            )
            raise ValidationError(
                "上下文超出模型窗口",
                {"reason": "context_overflow", "est_in": est_in, "window": spec.context_window, "model": spec.id},
            )
        req = CompletionRequest(
            spec=spec,
            messages=msgs,
            purpose=p,
            ctx=ctx,
            max_tokens=out_tokens,
            temperature=temperature,
            timeout_s=timeout_s or self.config.limits.default_timeout_s,
            json_schema=js,
            schema_name=schema_name_of(output_schema) if output_schema is not None else None,
            output_model=output_schema,
            native_schema=native,
        )
        adapter = self._adapter(spec.provider)
        logger.info(
            "llm call #%d purpose=%s model=%s schema=%s run=%s act=%s seat=%s",
            n,
            p,
            spec.id,
            req.schema_name,
            ctx.run_id,
            ctx.act_id,
            ctx.seat_id,
        )
        tokens_in = tokens_out = 0
        outcome = "failed"
        texts: list[str] = []
        t0 = time.monotonic()
        result: Any = None
        try:
            with self.limiter.slot(spec.provider):  # e.
                res = self._run_with_retry(lambda: adapter.complete(req))
                tokens_in, tokens_out = tokens_in + res.tokens_in, tokens_out + res.tokens_out
                texts.append(res.text)
                if output_schema is None:
                    result, outcome = res.text, "ok"
                else:  # f. 受限输出 + 一次修复
                    parsed, errors = validate_output(res.text, output_schema)
                    if parsed is None:
                        logger.warning(
                            "output of %s failed schema %s (%d error(s)); attempting one repair",
                            p,
                            req.schema_name,
                            len(errors),
                        )
                        repair_req = replace(
                            req,
                            repair=True,
                            messages=(
                                *msgs,
                                Message("assistant", res.text),
                                Message("user", repair_message(errors, js or {})),
                            ),
                        )
                        res2 = self._run_with_retry(lambda: adapter.complete(repair_req))
                        tokens_in, tokens_out = tokens_in + res2.tokens_in, tokens_out + res2.tokens_out
                        texts.append(res2.text)
                        parsed, errors = validate_output(res2.text, output_schema)
                        if parsed is None:
                            logger.error("repair failed for %s (schema %s)", p, req.schema_name)
                            raise ProviderError(
                                ErrorCode.E_MODEL_OUTPUT_INVALID,
                                "模型输出不符合要求的结构",
                                provider=spec.provider,
                                model=spec.id,
                                purpose=p.value,
                                errors=errors[:10],
                            )
                        outcome = "repaired"
                        logger.info("repair succeeded for %s", p)
                    else:
                        outcome = "ok"
                    result = parsed
        except ProviderFailure as exc:
            logger.warning("llm call #%d failed: %s", n, exc)
            raise to_domain_error(exc, model=spec.id, purpose=p.value) from exc
        except DomainError as exc:
            if exc.code in (ErrorCode.E_CANCELLED, ErrorCode.E_INTERRUPTED):
                outcome = "cancelled"
                logger.info("llm call #%d cancelled", n)
            raise
        except BaseException as exc:
            if not isinstance(exc, Exception):
                outcome = "cancelled"
                logger.info("llm call #%d cancelled (%s)", n, type(exc).__name__)
            raise
        finally:
            latency_ms = int((time.monotonic() - t0) * 1000)
            cost = cost_from_tokens(tokens_in, spec.price_in) + cost_from_tokens(tokens_out, spec.price_out)
            usage = Usage(
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cost_usd_micros=cost,
                model=spec.id,
                latency_ms=latency_ms,
                cost_unknown=not spec.price_known,
            )
            rec = UsageRecord(
                id=new_usage_id(),
                ts=self.clock.now(),
                purpose=p,
                provider=spec.provider,
                model=spec.id,
                outcome=outcome,
                modality="text",
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                units=tokens_in + tokens_out,
                unit_kind="tokens",
                cost_usd_micros=cost,
                cost_unknown=usage.cost_unknown,
                latency_ms=latency_ms,
                world_id=ctx.world_id,
                channel_id=ctx.channel_id,
                branch_id=ctx.branch_id,
                act_id=ctx.act_id,
                run_id=ctx.run_id,
                seat_id=ctx.seat_id,
                job_id=ctx.job_id,
                trace_id=ctx.trace_id or trace_id_var.get(),
            )
            self.ledger.safe_record(rec)  # g. 成败都记；独立短事务
            if self.config.keep_prompts:
                self._keep_prompt(rec, msgs, texts)
        return result, usage

    # ------------------------------------------------------------ 内部
    def _adapter(self, provider: str) -> Any:
        adapter = self.adapters(provider)
        if adapter is None:
            raise ProviderError(
                ErrorCode.E_PROVIDER_UNAVAILABLE,
                f"未配置的模型提供方：{provider}",
                provider=provider,
                reason="unknown_provider",
            )
        return adapter

    def _run_with_retry(self, fn: Callable[[], T]) -> T:
        """Transient 错误按指数退避重试（≤ max_retries 次）；429 遵守 retry-after（有上限）。"""
        schedule = retry_schedule(self.retry_policy, self.rng)
        attempt = 0
        while True:
            try:
                return fn()
            except ProviderTransient as exc:
                scheduled = next(schedule, None)
                if scheduled is None:
                    logger.warning("giving up after %d retr%s: %s", attempt, "y" if attempt == 1 else "ies", exc)
                    raise
                delay = delay_for(self.retry_policy, scheduled, exc.retry_after_s)
                attempt += 1
                logger.warning(
                    "transient provider error (%s, status=%s); retry %d/%d in %.2fs",
                    exc.provider,
                    exc.status,
                    attempt,
                    self.retry_policy.max_retries,
                    delay,
                )
                self.sleep(delay)

    def _keep_prompt(self, rec: UsageRecord, msgs: Sequence[Message], outputs: list[str]) -> None:
        try:
            base = Path(self.config.prompts_dir) if self.config.prompts_dir else self.secrets.home / "logs" / "prompts"
            folder = base / (rec.run_id or "_no_run")
            folder.mkdir(parents=True, exist_ok=True)
            payload = {
                "id": rec.id,
                "ts": iso(rec.ts),
                "purpose": str(rec.purpose),
                "model": rec.model,
                "outcome": rec.outcome,
                "messages": [{"role": m.role, "content": m.content} for m in msgs],
                "outputs": outputs,
            }
            (folder / f"{rec.id}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            logger.exception("could not keep prompt archive for %s", rec.id)

    def close(self) -> None:
        self.adapters.close()


def build_gateway(
    config: LlmConfig,
    *,
    uow_factory: Callable[..., Any],
    clock: Clock,
    secrets: SecretsStore,
    transport: httpx.BaseTransport | None = None,
    sleep: Sleep | None = None,
    rng: random.Random | None = None,
) -> Gateway:
    """组合根入口。``FIRESIDE_MODEL`` 环境变量在 ``llm.model`` 未设置时生效（便于容器 / CI）。"""
    env_model = os.environ.get("FIRESIDE_MODEL")
    if env_model and not config.model:
        logger.info("FIRESIDE_MODEL=%s applied to llm.model", env_model)
        config = config.model_copy(update={"model": env_model})
    adapters = AdapterRegistry(config, secrets, transport=transport)
    catalog = ModelCatalog(
        config.models, adapter_for=adapters, has_key=secrets.has, clock=clock, ttl_s=config.limits.availability_ttl_s
    )
    router = Router(RoutingPolicy.from_config(config), catalog)
    ledger = UsageLedger(uow_factory)
    if config.test.replay_path:
        TestProviderControl.load_replay(config.test.replay_path)
    gw = Gateway(
        config,
        uow_factory=uow_factory,
        clock=clock,
        secrets=secrets,
        adapters=adapters,
        catalog=catalog,
        router=router,
        ledger=ledger,
        sleep=sleep or default_sleep,
        rng=rng,
    )
    logger.info(
        "llm gateway built: model=%s test_mode=%s prefer_local=%s compatible_endpoints=%d",
        config.model,
        config.test_mode,
        config.routing.prefer_local,
        len(config.providers.compatible),
    )
    return gw


__all__ = ["AdapterRegistry", "Gateway", "build_gateway"]
