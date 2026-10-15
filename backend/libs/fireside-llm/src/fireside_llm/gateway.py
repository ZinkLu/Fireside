"""模型网关（02-llm.md §4.4）：同步调用管线 + 适配器工厂（``_providers`` 只在这里被构造）。"""

from __future__ import annotations

import json
import logging
import os
import random
import threading
from collections.abc import AsyncIterable, Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from pathlib import Path
from typing import Any, TypeVar

import httpx
from fireside_kernel.clock import Clock, iso
from fireside_kernel.errors import ErrorCode, ProviderError, ValidationError
from fireside_kernel.repositories import TransactionScope
from pydantic import BaseModel
from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.messages import AgentStreamEvent, ModelResponse

from fireside_llm._pai import Metering, split_messages
from fireside_llm._pai import metered as _metered
from fireside_llm._providers.anthropic import AnthropicAdapter
from fireside_llm._providers.base import ProviderAdapter
from fireside_llm._providers.openai import OpenAIAdapter
from fireside_llm._providers.openai_compatible import OpenAICompatibleAdapter, compatible_provider_name
from fireside_llm._providers.test import TestAdapter
from fireside_llm.config import CompatibleEndpoint, LlmConfig
from fireside_llm.embedding import EmbeddingService
from fireside_llm.errors import ProviderTransient
from fireside_llm.ledger import UsageLedger
from fireside_llm.limiter import ProviderLimiter
from fireside_llm.models.catalog import ModelCatalog
from fireside_llm.models.models_dev import ModelsDevStore
from fireside_llm.models.spec import ModelSpec
from fireside_llm.models.tokens import estimate_tokens
from fireside_llm.ports import LlmRepos
from fireside_llm.purposes import MEDIA_PURPOSES, Purpose, as_purpose
from fireside_llm.quote import QuoteEstimator
from fireside_llm.retry import RetryPolicy, Sleep, default_sleep, delay_for, pause, retry_schedule
from fireside_llm.routing import Router, RoutingPolicy
from fireside_llm.secrets import SecretsStore
from fireside_llm.settings import ProviderSettingsService
from fireside_llm.streaming import forward_output
from fireside_llm.testing import TestProviderControl
from fireside_llm.types import CallContext, Message, Quote, QuotePlan, Usage, UsageRecord

logger = logging.getLogger(__name__)

T = TypeVar("T")


def _require_complete_text(ctx: RunContext[None], output: str) -> str:
    """提供方明确报告截尾时，使用已有的输出修复机会。"""
    last = ctx.messages[-1] if ctx.messages else None
    if isinstance(last, ModelResponse) and last.finish_reason == "length":
        raise ModelRetry("模型输出因长度上限而截断。请在相同输出上限内重新给出更简洁但完整的结果，不要接续残句。")
    return output


# ---------------------------------------------------------------- 适配器工厂
class AdapterRegistry:
    """provider name → adapter（懒构造、可失效重建）。"""

    def __init__(
        self, config: LlmConfig, secrets: SecretsStore, *, transport: httpx.BaseTransport | None = None
    ) -> None:
        self.config = config
        self.secrets = secrets
        self.transport = transport
        from fireside_llm.providers import ProviderContext, discover_provider_plugins

        self.plugin_context = ProviderContext(config=config, secrets=secrets, transport=transport)
        self.plugins = discover_provider_plugins() if config.load_entry_points else {}
        self._adapters: dict[str, ProviderAdapter] = {}
        self._lock = threading.Lock()

    def providers(self) -> list[str]:
        return [
            "anthropic",
            "openai",
            "test",
            *(compatible_provider_name(c.name) for c in self.config.providers.compatible),
            *self.plugins,
        ]

    def compatible_endpoint(self, provider: str) -> CompatibleEndpoint | None:
        if not provider.startswith("openai_compatible:"):
            return None
        name = provider.partition(":")[2]
        return next((ep for ep in self.config.providers.compatible if ep.name == name), None)

    def has_key(self, provider: str) -> bool:
        plugin = self.plugins.get(provider)
        return (plugin is not None and not plugin.requires_key) or self.secrets.has(provider)

    def _build(self, provider: str) -> ProviderAdapter | None:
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
        endpoint = self.compatible_endpoint(provider)
        if endpoint is not None:
            return OpenAICompatibleAdapter(
                endpoint, lambda n=endpoint.name: self.secrets.get(n), transport=self.transport
            )
        plugin = self.plugins.get(provider)
        return plugin.adapter_factory(self.plugin_context) if plugin is not None else None

    def __call__(self, provider: str) -> ProviderAdapter | None:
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
    """唯一一条通往语言模型的路。全异步；每提供方并发受 ``ProviderLimiter``（异步信号量）约束。"""

    def __init__(
        self,
        config: LlmConfig,
        *,
        repos: LlmRepos,
        transaction: TransactionScope,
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
        self.repos = repos
        self.transaction = transaction
        self.clock = clock
        self.secrets = secrets
        self.adapters = adapters
        self.catalog = catalog
        self.router = router
        self.ledger = ledger
        self.sleep = sleep
        self.rng = rng or random.Random()  # noqa: S311  重试抖动，非安全用途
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
            repos=repos,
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

    async def quote(self, plan: QuotePlan, ctx: CallContext) -> Quote:
        return await self.quoter.quote(plan, ctx)

    async def embed(self, texts: Sequence[str], *, ctx: CallContext) -> list[list[float]]:
        return await self.embeddings.embed(texts, ctx=ctx)

    async def call(
        self,
        purpose: Purpose | str,
        messages: Sequence[Message],
        *,
        ctx: CallContext,
        output_schema: type[BaseModel] | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        timeout_s: float | None = None,
        on_output: Callable[[str], None] | None = None,
    ) -> tuple[Any, Usage]:
        """一次无工具的模型调用（§4.1b）：一次性 pydantic-ai ``Agent``，输出校验失败修复一次。

        ``on_output`` 收到当前模型响应的累计输出（文本或结构化输出的原始 JSON，只观察）；传了就以流式请求模型。
        """
        p = self._check_purpose(purpose)
        async with self.metered(
            p, ctx, output_model=output_schema, max_tokens=max_tokens, temperature=temperature, timeout_s=timeout_s
        ) as m:
            instructions, prompt, history = split_messages(messages)
            agent: Agent[None, Any] = Agent(
                m.model,
                output_type=m.output_spec(output_schema),
                instructions=instructions,
                retries={"tools": 0, "output": 1},
                name=f"gateway.{p.value}",
            )
            if output_schema is None:
                agent.output_validator(_require_complete_text)

            async def observe(_: RunContext[None], events: AsyncIterable[AgentStreamEvent]) -> None:
                if on_output is not None:
                    await forward_output(events, on_output)

            result = await agent.run(
                prompt,
                message_history=history or None,
                model_settings=m.settings,
                event_stream_handler=observe if on_output is not None else None,
            )
            output = result.output
        if m.usage is None:  # finish() 在会话退出时必然写入
            raise RuntimeError("metering session closed without usage")
        return output, m.usage

    def metered(
        self,
        purpose: Purpose | str,
        ctx: CallContext,
        *,
        output_model: type[BaseModel] | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        timeout_s: float | None = None,
    ) -> AbstractAsyncContextManager[Metering]:
        """给 agents 包用的计量会话：``async with gw.metered(...) as m: Agent(m.model, ...)``。

        一个会话 = 一次逻辑调用 = 账本一条（含其中的工具循环与修复）。
        """
        p = self._check_purpose(purpose)
        return _metered(
            self, p, ctx, output_model=output_model, max_tokens=max_tokens, temperature=temperature, timeout_s=timeout_s
        )

    def _check_purpose(self, purpose: Purpose | str) -> Purpose:
        p = as_purpose(purpose)
        if p in MEDIA_PURPOSES or p == Purpose.embed:
            raise ValidationError(
                f"用途 {p.value} 不经文本网关", {"reason": "purpose_not_supported", "purpose": p.value}
            )
        TestProviderControl.check_allowed()
        return p

    # ------------------------------------------------------------ 内部
    def _adapter(self, provider: str) -> ProviderAdapter:
        adapter = self.adapters(provider)
        if adapter is None:
            raise ProviderError(
                ErrorCode.E_PROVIDER_UNAVAILABLE,
                f"未配置的提供方：{provider}",
                provider=provider,
                reason="unknown_provider",
            )
        return adapter

    async def _run_with_retry(self, fn: Callable[[], Awaitable[T]]) -> T:
        """Transient 错误按指数退避重试（≤ max_retries 次）；429 遵守 retry-after（有上限）。"""
        schedule = retry_schedule(self.retry_policy, self.rng)
        attempt = 0
        while True:
            try:
                return await fn()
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
                await pause(self.sleep, delay)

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
    repos: LlmRepos,
    transaction: TransactionScope,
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
    dev = config.models_dev
    catalog = ModelCatalog(
        config.models,
        adapter_for=adapters,
        has_key=adapters.has_key,
        clock=clock,
        ttl_s=config.limits.availability_ttl_s,
        models_dev=ModelsDevStore(
            cache_path=Path(dev.cache_path)
            if dev.cache_path
            else (secrets.home / "cache" / "models-dev.json" if secrets.persistent else None),
            url=dev.url,
            timeout_s=dev.timeout_s,
            transport=transport,
        ),
    )
    for name in adapters.plugins:
        try:
            adapter = adapters(name)
            specs: list[ModelSpec] = adapter.list_models() if adapter is not None else []
            if any(spec.provider != name or not spec.id.startswith(f"{name}:") for spec in specs):
                raise ValueError("插件模型必须使用自己的提供方和名称前缀")
            for spec in specs:
                catalog.register(spec)
        except Exception:  # noqa: BLE001 - 插件目录/构造失败不影响其它提供方
            logger.exception("plugin model discovery failed: %s", name)
    router = Router(RoutingPolicy.from_config(config), catalog)
    ledger = UsageLedger(repos, transaction)
    if config.test.replay_path:
        TestProviderControl.load_replay(config.test.replay_path)
    gw = Gateway(
        config,
        repos=repos,
        transaction=transaction,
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
        "llm gateway built: model=%s test_mode=%s compatible_endpoints=%d",
        config.model,
        config.test_mode,
        len(config.providers.compatible),
    )
    return gw


__all__ = ["AdapterRegistry", "Gateway", "build_gateway"]
