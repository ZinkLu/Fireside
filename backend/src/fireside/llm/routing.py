"""Resolve the forced model, seat override, configured default or available provider in that order."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from fireside_kernel.errors import ErrorCode, ProviderError

from fireside.llm.config import TEST_MODEL_ID, LlmConfig, ModelDefaults
from fireside.llm.models.catalog import ModelCatalog
from fireside.llm.purposes import as_purpose, slot_for
from fireside.models.llm import CallContext, ModelSlot, ModelSpec, Purpose, Tier

logger = logging.getLogger(__name__)

#: Catalog tiers in automatic selection order for each slot.
_AUTO_TIERS: dict[ModelSlot, tuple[Tier, ...]] = {
    ModelSlot.default: (Tier.standard, Tier.strong, Tier.cheap, Tier.local),
    ModelSlot.cheap: (Tier.cheap, Tier.standard, Tier.local),
}


def _embed_only(spec: ModelSpec) -> bool:
    return bool(spec.capabilities) and spec.capabilities <= {"embeddings"}


@dataclass(frozen=True, kw_only=True)
class RoutingPolicy:
    defaults: ModelDefaults = field(default_factory=ModelDefaults)
    force_model: str | None = None  # The test shorthand resolves to test:default.

    @classmethod
    def from_config(cls, cfg: LlmConfig, defaults: ModelDefaults | None = None) -> RoutingPolicy:
        if cfg.test_mode:
            return cls(defaults=defaults or ModelDefaults(), force_model=TEST_MODEL_ID)
        return cls(defaults=defaults or ModelDefaults(), force_model=cfg.model or None)


def _unavailable(model: str, provider: str | None, reason: str, **extra: object) -> ProviderError:
    return ProviderError(
        ErrorCode.E_PROVIDER_UNAVAILABLE,
        "Configure a provider and API key or select the offline test model",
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
        """Apply new default models immediately."""
        self.policy = RoutingPolicy(defaults=defaults, force_model=self.policy.force_model)
        logger.info("model defaults updated: %s", defaults.model_dump())

    def resolve(self, purpose: Purpose | str, ctx: CallContext) -> ModelSpec:
        p = as_purpose(purpose)
        forced = self.policy.force_model
        if forced:
            return self._pick(forced)
        if ctx.model_override:
            return self._pick(ctx.model_override)
        slot = slot_for(p)
        spec = self._slot(slot)
        logger.debug("resolve %s → %s (slot %s)", p, spec.id, slot)
        return spec

    def effective_defaults(self) -> ModelDefaults:
        """List the models currently selected for the default slots."""
        out: dict[str, str] = {}
        for slot in (ModelSlot.default, ModelSlot.cheap):
            try:
                out[slot.value] = self._slot(slot).id
            except ProviderError:
                out[slot.value] = ""
        return ModelDefaults.model_validate(out)

    def _slot(self, slot: ModelSlot) -> ModelSpec:
        configured = getattr(self.policy.defaults, slot.value)
        if configured:
            return self._pick(configured)
        if slot == ModelSlot.cheap and self.policy.defaults.default:
            # Without a separate cheap model, lightweight tasks use the default.
            return self._pick(self.policy.defaults.default)
        auto = self._auto(slot)
        if auto is None:
            raise _unavailable("", None, "no_default_model", slot=slot.value)
        return auto

    def _auto(self, slot: ModelSlot) -> ModelSpec | None:
        specs = [
            s
            for s in self.catalog.specs()
            if s.provider != "test"
            and s.auto
            and not _embed_only(s)
            and (slot != ModelSlot.default or "tools" in s.capabilities)
        ]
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
