"""模型解析（02-llm.md §4.3，D-057）：这次调用用哪个模型。

优先级：``ctx.model_override``（Agent 档案选的模型）> 强制模型（``llm.model`` / ``FIRESIDE_MODEL``，开发与 CI）
> 设置页的缺省槽位（default / cheap / embed）> 自动：从有密钥的提供方里按目录分档挑一个
（只看精选目录、本地发现与配置新增的模型；models.dev 补齐的其余模型要点名才用）。

这一层不再有档位路由、按用途的档位表、命门幕提升或回退链——选模型是 Agent 的事。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from fireside_kernel.errors import ErrorCode, ProviderError

from fireside_llm.config import TEST_EMBED_MODEL_ID, TEST_MODEL_ID, LlmConfig, ModelDefaults
from fireside_llm.models.catalog import ModelCatalog
from fireside_llm.models.spec import ModelSpec
from fireside_llm.purposes import ModelSlot, Purpose, Tier, as_purpose, slot_for
from fireside_llm.types import CallContext

logger = logging.getLogger(__name__)

#: 自动挑选时每个槽位认的目录分档（按顺序）。
_AUTO_TIERS: dict[ModelSlot, tuple[Tier, ...]] = {
    ModelSlot.default: (Tier.standard, Tier.strong, Tier.cheap, Tier.local),
    ModelSlot.cheap: (Tier.cheap, Tier.standard, Tier.local),
}


def _embed_only(spec: ModelSpec) -> bool:
    return bool(spec.capabilities) and spec.capabilities <= {"embeddings"}


@dataclass(frozen=True, kw_only=True)
class RoutingPolicy:
    defaults: ModelDefaults = field(default_factory=ModelDefaults)
    force_model: str | None = None  # 强制模型（test 模式 = test:default）
    force_embed_model: str | None = None

    @classmethod
    def from_config(cls, cfg: LlmConfig, defaults: ModelDefaults | None = None) -> RoutingPolicy:
        if cfg.test_mode:
            return cls(
                defaults=defaults or ModelDefaults(), force_model=TEST_MODEL_ID, force_embed_model=TEST_EMBED_MODEL_ID
            )
        return cls(defaults=defaults or ModelDefaults(), force_model=cfg.model or None)


def _unavailable(model: str, provider: str | None, reason: str, **extra: object) -> ProviderError:
    return ProviderError(
        ErrorCode.E_PROVIDER_UNAVAILABLE,
        "没有可用的文本服务：请在设置里配置服务与 API 密钥，或使用离线测试",
        provider=provider,
        model=model,
        reason=reason,
        **extra,
    )


class Router:
    def __init__(self, policy: RoutingPolicy, catalog: ModelCatalog) -> None:
        self.policy = policy
        self.catalog = catalog

    def set_defaults(self, defaults: ModelDefaults) -> None:
        """设置页改了缺省模型：立即生效（不重启）。"""
        self.policy = RoutingPolicy(
            defaults=defaults, force_model=self.policy.force_model, force_embed_model=self.policy.force_embed_model
        )
        logger.info("model defaults updated: %s", defaults.model_dump())

    # ------------------------------------------------------------ 公共
    def resolve(self, purpose: Purpose | str, ctx: CallContext) -> ModelSpec:
        p = as_purpose(purpose)
        if p == Purpose.embed:
            return self.resolve_embed()
        forced = self.policy.force_model
        override = ctx.model_override
        if override and not (forced == TEST_MODEL_ID and not override.startswith("test:")):
            spec = self._pick(override)
            logger.debug("resolve %s → %s (agent model)", p, spec.id)
            return spec
        if forced:
            spec = self._pick(forced)
            logger.debug("resolve %s → %s (forced)", p, spec.id)
            return spec
        slot = slot_for(p)
        spec = self._slot(slot)
        logger.debug("resolve %s → %s (slot %s)", p, spec.id, slot)
        return spec

    def resolve_embed(self) -> ModelSpec:
        if self.policy.force_embed_model:
            return self._pick(self.policy.force_embed_model)
        if self.policy.defaults.embed:
            return self._pick(self.policy.defaults.embed)
        for spec in self.catalog.specs():
            if spec.provider == "test" or not spec.auto or "embeddings" not in spec.capabilities:
                continue
            if self.catalog.availability(spec).ok:
                logger.debug("embed model auto-picked: %s", spec.id)
                return spec
        raise _unavailable("", None, "no_embed_model")

    def effective_defaults(self) -> ModelDefaults:
        """槽位实际会用到的模型（空槽位按自动挑选补上；挑不到留空）——设置页展示用。"""
        out: dict[str, str] = {}
        for slot in (ModelSlot.default, ModelSlot.cheap):
            try:
                out[slot.value] = self._slot(slot).id
            except ProviderError:
                out[slot.value] = ""
        try:
            out[ModelSlot.embed.value] = self.resolve_embed().id
        except ProviderError:
            out[ModelSlot.embed.value] = ""
        return ModelDefaults.model_validate(out)

    # ------------------------------------------------------------ 内部
    def _slot(self, slot: ModelSlot) -> ModelSpec:
        configured = getattr(self.policy.defaults, slot.value)
        if configured:
            return self._pick(configured)
        if slot == ModelSlot.cheap and self.policy.defaults.default:
            return self._pick(self.policy.defaults.default)  # 只配了缺省模型：轻活也用它
        auto = self._auto(slot)
        if auto is None:
            raise _unavailable("", None, "no_default_model", slot=slot.value)
        return auto

    def _auto(self, slot: ModelSlot) -> ModelSpec | None:
        specs = [s for s in self.catalog.specs() if s.provider != "test" and s.auto and not _embed_only(s)]
        for tier in _AUTO_TIERS.get(slot, ()):
            for spec in specs:
                if spec.tier == tier and self.catalog.availability(spec).ok:
                    logger.debug("slot %s auto-picked %s (tier %s)", slot, spec.id, tier)
                    return spec
        return None

    def _pick(self, model_id: str) -> ModelSpec:
        spec = self.catalog.require(model_id)
        av = self.catalog.availability(spec)
        if av.ok:
            return spec
        logger.warning("model %s unavailable: %s", model_id, av.detail)
        raise _unavailable(model_id, spec.provider, av.detail or "unavailable")


__all__ = ["ModelDefaults", "Router", "RoutingPolicy"]
