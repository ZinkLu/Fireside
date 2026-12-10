"""Model gateway and provider adapter registry."""

from __future__ import annotations

import json
import logging
import os
import random
import threading
from collections.abc import AsyncIterable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from pathlib import Path
from typing import Any, TypeVar

import httpx
from fireside_kernel.clock import Clock, iso
from fireside_kernel.errors import ErrorCode, ProviderError, ValidationError
from fireside_kernel.repositories import TransactionScope
from fireside_llmkit.limiter import ProviderLimiter
from fireside_llmkit.retry import RetryPolicy, Sleep, default_sleep
from pydantic import BaseModel
from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.messages import AgentStreamEvent, ModelResponse

from fireside.llm._pai import MeteredModel, Metering, ModelPool, split_messages
from fireside.llm._pai import metered as _metered
from fireside.llm._providers.anthropic import AnthropicAdapter
from fireside.llm._providers.base import ProviderAdapter
from fireside.llm._providers.openai import OpenAIAdapter
from fireside.llm._providers.openai_compatible import OpenAICompatibleAdapter
from fireside.llm._providers.test import TestAdapter
from fireside.llm.config import LlmConfig, ProviderConfig
from fireside.llm.decision import DecisionRoute, decide, select_decision_route
from fireside.llm.ledger import UsageLedger
from fireside.llm.models.catalog import ModelCatalog
from fireside.llm.models.models_dev import ModelsDevStore
from fireside.llm.models.tokens import estimate_tokens
from fireside.llm.purposes import as_purpose
from fireside.llm.quote import QuoteEstimator
from fireside.llm.routing import Router, RoutingPolicy
from fireside.llm.secrets import SecretsStore
from fireside.llm.streaming import forward_output
from fireside.llm.testing import TestProviderControl
from fireside.models.llm import (
    DECISION_PURPOSES,
    CallContext,
    DecisionRequest,
    DecisionResult,
    Message,
    ModelSpec,
    Purpose,
    Quote,
    QuotePlan,
    Usage,
    UsageRecord,
)
from fireside.store.repositories import Repositories

logger = logging.getLogger(__name__)

T = TypeVar("T")


def _require_complete_text(ctx: RunContext[None], output: str) -> str:
    """Reject an incomplete or truncated response."""
    last = ctx.messages[-1] if ctx.messages else None
    if isinstance(last, ModelResponse):
        if last.finish_reason == "length":
            raise ModelRetry(
                "The output exceeded the length limit. Return a shorter complete answer within the same limit."
            )
        if last.finish_reason == "content_filter":
            # The SDK raises ContentFilterError only on empty output. Detect partially filtered responses as well.
            raise ProviderError(
                ErrorCode.E_PROVIDER_REJECTED, "The provider rejected the request", reason="content_policy"
            )
    return output


class AdapterRegistry:
    """Own provider adapters and their client resources."""

    def __init__(
        self, config: LlmConfig, secrets: SecretsStore, *, transport: httpx.BaseTransport | None = None
    ) -> None:
        self.config = config
        self.secrets = secrets
        self.transport = transport
        from fireside.llm.providers import ProviderContext, discover_provider_plugins

        self.plugin_context = ProviderContext(config=config, secrets=secrets, transport=transport)
        self.plugins = discover_provider_plugins() if config.load_entry_points else {}
        self._adapters: dict[str, ProviderAdapter] = {}
        self._lock = threading.Lock()

    def providers(self) -> list[str]:
        return ["test", *(config.adapter_name(name) for name, config in self.config.providers.items())]

    def compatible_endpoint(self, provider: str) -> ProviderConfig | None:
        if not provider.startswith("openai_compatible:"):
            return None
        name = provider.partition(":")[2]
        endpoint = self.config.providers.get(name)
        return endpoint if endpoint is not None and endpoint.kind == "openai_compatible" else None

    def has_key(self, provider: str) -> bool:
        plugin = self.plugins.get(provider)
        if plugin is not None and not plugin.requires_key:
            return True
        name = provider.partition(":")[2] if provider.startswith("openai_compatible:") else provider
        return self.secrets.has(name)

    def _build(self, provider: str) -> ProviderAdapter | None:
        if provider == "test":
            return TestAdapter()
        configured = next(
            ((name, item) for name, item in self.config.providers.items() if item.adapter_name(name) == provider),
            None,
        )
        if configured is None:
            return None
        name, item = configured
        endpoint = item.endpoint(name, self.config.timeout_s)
        if item.kind == "anthropic":
            return AnthropicAdapter(endpoint, lambda: self.secrets.get(name), transport=self.transport)
        if item.kind == "openai":
            return OpenAIAdapter(endpoint, lambda: self.secrets.get(name), transport=self.transport)
        if item.kind == "openai_compatible":
            return OpenAICompatibleAdapter(
                name,
                item,
                lambda: self.secrets.get(name),
                transport=self.transport,
                default_timeout_s=self.config.timeout_s,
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


class Gateway:
    """Route, execute and meter model calls."""

    def __init__(
        self,
        config: LlmConfig,
        *,
        repos: Repositories,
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
        self.rng = rng or random.Random()  # noqa: S311 - Retry jitter only.
        self.retry_policy = RetryPolicy(**config.retry.model_dump())
        per_provider = {item.adapter_name(name): item.max_concurrency for name, item in config.providers.items()}
        self.limiter = ProviderLimiter(
            config.limits.per_provider_concurrency, {k: v for k, v in per_provider.items() if v}
        )
        self.quoter = QuoteEstimator(router, ledger)
        #: Provider models and their HTTP clients, shared by every call until the gateway closes.
        self.models = ModelPool(self)
        # Chosen once, here: a route is never switched at runtime, so a failing decision model stays visible.
        self.decision_routes: dict[Purpose, DecisionRoute] = {}
        for purpose in sorted(DECISION_PURPOSES):
            route = select_decision_route(config, secrets.has, purpose)
            if route is None:
                logger.warning("no decision model or language model can answer %s", purpose.value)
                continue
            self.decision_routes[purpose] = route
            logger.info("decision route for %s: %s (%s)", purpose.value, route.model, route.reason)

    def resolve_model(self, purpose: Purpose | str, ctx: CallContext) -> ModelSpec:
        return self.router.resolve(purpose, ctx)

    def model(self, spec: ModelSpec) -> MeteredModel:
        """The shared model of a specification. Its requests are accounted to the `metered()` scope they run in."""
        return self.models.model(spec)

    def supports_tools(self, spec: ModelSpec) -> bool:
        """Whether the model calls tools natively, as its catalog entry states (models.dev or the endpoint)."""
        return "tools" in spec.capabilities

    def require_tools(self, spec: ModelSpec) -> ModelSpec:
        """Refuse a model without native tool calling before any request: tool-requiring work has no fallback."""
        if not self.supports_tools(spec):
            raise ValidationError(
                f"Model {spec.id} lacks the tools capability (native tool calling) that AI hosting and authoring "
                "require. Choose a model with tool calling, or set tools: true on its compatible endpoint when the "
                "endpoint supports them.",
                {"reason": "tools_unsupported", "model": spec.id, "capability": "tools"},
            )
        return spec

    def require_tool_model(self, model_id: str) -> ModelSpec:
        """A model chosen for AI hosting or authoring: known to the catalog and calling tools natively."""
        return self.require_tools(self.catalog.require(model_id))

    def estimate_tokens(self, text: str, model_id: str | None = None) -> int:
        return estimate_tokens(text, model_id)

    async def quote(self, plan: QuotePlan, ctx: CallContext) -> Quote:
        return await self.quoter.quote(plan, ctx)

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
        """Run a text or structured request and return its accounted usage."""
        p = self._check_purpose(purpose)
        async with self.metered(
            p, ctx, output_model=output_schema, max_tokens=max_tokens, temperature=temperature, timeout_s=timeout_s
        ) as m:
            instructions, prompt, history = split_messages(messages)
            agent: Agent[None, Any] = Agent(
                m.model,
                output_type=m.output_spec(output_schema),
                instructions=instructions,
                capabilities=[m.capability],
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
        if m.usage is None:  # Exiting the session records usage via finish().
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
        """Open a metering session for a complete tool loop."""
        p = self._check_purpose(purpose)
        return _metered(
            self, p, ctx, output_model=output_model, max_tokens=max_tokens, temperature=temperature, timeout_s=timeout_s
        )

    def decision_route(self, purpose: Purpose) -> DecisionRoute | None:
        """Who answers this decision purpose, as chosen when the gateway was assembled; None when nothing can."""
        return self.decision_routes.get(purpose)

    async def decide(self, purpose: Purpose | str, request: DecisionRequest, *, ctx: CallContext) -> DecisionResult:
        """Ask the purpose's assembled decision route: typed answers to Choice questions.

        The route is the purpose's decision model, or the language model chosen in its place at assembly. Failures
        raise; nothing else is tried instead.
        """
        return await decide(self, self._check_purpose(purpose), request, ctx)

    def _check_purpose(self, purpose: Purpose | str) -> Purpose:
        p = as_purpose(purpose)
        TestProviderControl.check_allowed()
        return p

    def _adapter(self, provider: str) -> ProviderAdapter:
        adapter = self.adapters(provider)
        if adapter is None:
            raise ProviderError(
                ErrorCode.E_PROVIDER_UNAVAILABLE,
                f"Provider is not configured: {provider}",
                provider=provider,
                reason="unknown_provider",
            )
        return adapter

    def _keep_prompt(self, rec: UsageRecord, msgs: Sequence[Message], outputs: list[str]) -> None:
        try:
            base = Path(self.config.prompts_dir) if self.config.prompts_dir else self.secrets.home / "logs" / "prompts"
            folder = base / (rec.game_id or "_no_game")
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

    async def aclose(self) -> None:
        """Close the pooled provider clients, then the adapters."""
        await self.models.aclose()
        self.close()


def build_gateway(
    config: LlmConfig,
    *,
    repos: Repositories,
    transaction: TransactionScope,
    clock: Clock,
    secrets: SecretsStore,
    transport: httpx.BaseTransport | None = None,
    sleep: Sleep | None = None,
    rng: random.Random | None = None,
) -> Gateway:
    """Assemble a configured gateway with injected persistence and credentials."""
    env_model = os.environ.get("FIRESIDE_MODEL")
    if env_model and not config.model:
        logger.info("FIRESIDE_MODEL=%s applied to llm.model", env_model)
        config = LlmConfig.model_validate({**config.model_dump(), "model": env_model})
    adapters = AdapterRegistry(config, secrets, transport=transport)
    dev = config.models_dev
    catalog = ModelCatalog(
        config,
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
        sum(item.kind == "openai_compatible" for item in config.providers.values()),
    )
    return gw


__all__ = ["AdapterRegistry", "Gateway", "build_gateway"]
