"""路由（02-llm.md §4.3）：用途 → 档位 → 模型。

优先级：``ctx.model_override`` > channel 级 ``tier_overrides`` > 命门幕提升 > ``prefer_local``
> ``tier_model`` > ``fallbacks``。
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field

from fireside_kernel.errors import ErrorCode, ProviderError

from fireside_llm.config import TEST_EMBED_MODEL_ID, TEST_MODEL_ID, LlmConfig
from fireside_llm.models.catalog import ModelCatalog
from fireside_llm.models.spec import ModelSpec
from fireside_llm.purposes import DEFAULT_KEY_ACT_UPGRADE, DEFAULT_PURPOSE_TIER, Purpose, Tier, as_purpose
from fireside_llm.types import CallContext

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class RoutingPolicy:
    purpose_tier: Mapping[Purpose, Tier] = field(default_factory=lambda: dict(DEFAULT_PURPOSE_TIER))
    tier_model: Mapping[Tier, str] = field(default_factory=dict)
    key_act_upgrade: frozenset[Purpose] = DEFAULT_KEY_ACT_UPGRADE
    prefer_local: bool = False
    fallbacks: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    embed_model: str = ""
    force_model: str | None = None  # "llm.model"：所有档位都走它（test 模式 = test:default）

    @classmethod
    def from_config(cls, cfg: LlmConfig) -> RoutingPolicy:
        r = cfg.routing
        purpose_tier: dict[Purpose, Tier] = dict(DEFAULT_PURPOSE_TIER)
        for k, v in r.purpose_tier.items():
            purpose_tier[Purpose(k)] = Tier(v)
        tier_model = {Tier(k): v for k, v in r.tier_model.items()}
        upgrade = (
            frozenset(Purpose(p) for p in r.key_act_upgrade)
            if r.key_act_upgrade is not None
            else DEFAULT_KEY_ACT_UPGRADE
        )
        force = None
        embed_model = r.embed_model
        if cfg.test_mode:
            force = TEST_MODEL_ID
            embed_model = TEST_EMBED_MODEL_ID
        elif cfg.model:
            force = cfg.model
        return cls(
            purpose_tier=purpose_tier,
            tier_model=tier_model,
            key_act_upgrade=upgrade,
            prefer_local=r.prefer_local,
            fallbacks={k: tuple(v) for k, v in r.fallbacks.items()},
            embed_model=embed_model,
            force_model=force,
        )


def _unavailable(model: str, provider: str | None, reason: str, **extra: object) -> ProviderError:
    return ProviderError(
        ErrorCode.E_PROVIDER_UNAVAILABLE,
        "没有可用的模型：请配置密钥、接入本地模型，或使用 test 模型",
        provider=provider,
        model=model,
        reason=reason,
        **extra,
    )


class Router:
    def __init__(self, policy: RoutingPolicy, catalog: ModelCatalog) -> None:
        self.policy = policy
        self.catalog = catalog

    # ------------------------------------------------------------ 公共
    def tier_for(self, purpose: Purpose | str, ctx: CallContext) -> Tier:
        p = as_purpose(purpose)
        overrides = ctx.tier_overrides or {}
        if p.value in overrides:
            tier = Tier(overrides[p.value])
            logger.debug("purpose %s tier overridden by channel → %s", p, tier)
        else:
            tier = self.policy.purpose_tier.get(p, Tier.standard)
        if ctx.is_key_act and p in self.policy.key_act_upgrade:
            logger.debug("key act: purpose %s upgraded %s → strong", p, tier)
            tier = Tier.strong
        return tier

    def resolve(self, purpose: Purpose | str, ctx: CallContext) -> ModelSpec:
        p = as_purpose(purpose)
        if p == Purpose.embed:
            return self.resolve_embed()
        # 1. 席位级覆盖
        if ctx.model_override and not (
            self.policy.force_model == TEST_MODEL_ID and not ctx.model_override.startswith("test:")
        ):
            spec = self._pick(ctx.model_override, reason_source="model_override")
            logger.debug("resolve %s → %s (model_override)", p, spec.id)
            return spec
        if self.policy.force_model:
            spec = self._pick(self.policy.force_model, reason_source="llm.model")
            logger.debug("resolve %s → %s (forced)", p, spec.id)
            return spec
        # 2-3. 档位（channel 覆盖 + 命门幕提升）
        tier = self.tier_for(p, ctx)
        # 4. 本地优先
        if self.policy.prefer_local and tier in (Tier.cheap, Tier.standard):
            local = self._first_available_local()
            if local is not None:
                logger.debug("resolve %s → %s (prefer_local, tier %s → local)", p, local.id, tier)
                return local
        # 5. 档位模型 + fallbacks
        model_id = self._tier_model(tier, ctx)
        if not model_id and tier == Tier.local:
            local = self._first_available_local()
            if local is not None:
                return local
            raise _unavailable("", None, "no_local_model", tier=tier.value)
        if not model_id:
            raise _unavailable("", None, "tier_unconfigured", tier=tier.value)
        spec = self._pick(model_id, reason_source=f"tier:{tier.value}")
        logger.debug("resolve %s (tier %s, key_act=%s) → %s", p, tier, ctx.is_key_act, spec.id)
        return spec

    def resolve_embed(self) -> ModelSpec:
        model_id = self.policy.embed_model or TEST_EMBED_MODEL_ID
        return self._pick(model_id, reason_source="embed_model")

    # ------------------------------------------------------------ 内部
    def _tier_model(self, tier: Tier, ctx: CallContext) -> str:
        overrides = ctx.tier_overrides or {}
        key = f"tier:{tier.value}"
        if key in overrides:
            return overrides[key]
        return self.policy.tier_model.get(tier, "")

    def _first_available_local(self) -> ModelSpec | None:
        for spec in self.catalog.local_specs():
            if self.catalog.availability(spec).ok:
                return spec
        return None

    def _pick(self, model_id: str, *, reason_source: str) -> ModelSpec:
        spec = self.catalog.require(model_id)
        av = self.catalog.availability(spec)
        if av.ok:
            return spec
        chain = self.policy.fallbacks.get(model_id, ())
        for alt in chain:
            alt_spec = self.catalog.get(alt)
            if alt_spec is not None and self.catalog.availability(alt_spec).ok:
                logger.warning("model %s unavailable (%s); falling back to %s", model_id, av.detail, alt)
                return alt_spec
        logger.warning("model %s unavailable (%s; via %s), no usable fallback", model_id, av.detail, reason_source)
        raise _unavailable(model_id, spec.provider, av.detail or "unavailable")
