"""Resolve forced, seat, role, purpose and slot selections from the YAML registry."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from fireside_kernel.errors import ErrorCode, ProviderError, ValidationError

from fireside.llm.config import TEST_MODEL_ID, LlmConfig, ModelDefaults
from fireside.llm.models.catalog import ModelCatalog
from fireside.llm.purposes import as_purpose, slot_for
from fireside.models.llm import DECISION_PURPOSES, CallContext, ModelSlot, ModelSpec, Purpose

logger = logging.getLogger(__name__)


def _unavailable(model: str, provider: str | None, reason: str, **extra: object) -> ProviderError:
    return ProviderError(
        ErrorCode.E_PROVIDER_UNAVAILABLE,
        "Configure the provider credential or select the offline test model",
        provider=provider,
        model=model,
        reason=reason,
        **extra,
    )


@dataclass(frozen=True, kw_only=True)
class RoutingPolicy:
    defaults: ModelDefaults = field(default_factory=ModelDefaults)
    purposes: dict[Purpose, str] = field(default_factory=dict)
    force_model: str | None = None

    @classmethod
    def from_config(cls, cfg: LlmConfig, defaults: ModelDefaults | None = None) -> RoutingPolicy:
        if cfg.test_mode:
            return cls(defaults=defaults or cfg.slots, purposes=dict(cfg.purposes), force_model=TEST_MODEL_ID)
        return cls(defaults=defaults or cfg.slots, purposes=dict(cfg.purposes), force_model=cfg.model or None)


class Router:
    def __init__(self, policy: RoutingPolicy, catalog: ModelCatalog) -> None:
        self.policy = policy
        self.catalog = catalog

    def set_defaults(self, defaults: ModelDefaults) -> None:
        """Test hook for constructing a routing policy without an HTTP settings API."""
        self.policy = RoutingPolicy(
            defaults=defaults, purposes=dict(self.policy.purposes), force_model=self.policy.force_model
        )

    def resolve(self, purpose: Purpose | str, ctx: CallContext) -> ModelSpec:
        p = as_purpose(purpose)
        if p in DECISION_PURPOSES:
            # Checked before any forced model: a decision purpose is answered only through Gateway.decide, whose
            # route the gateway chose once at assembly; no text purpose resolves for it.
            raise ValidationError(
                f"{p.value} is answered only through the gateway's decision route and has no text model",
                {"purpose": p.value, "key": f"llm.decision_models.{p.value}"},
            )
        if self.policy.force_model:
            return self.pick(self.policy.force_model)
        if ctx.model_override:
            return self.pick(ctx.model_override)
        purpose_model = self.policy.purposes.get(p)
        if purpose_model:
            return self.pick(purpose_model)
        spec = self._slot(slot_for(p))
        logger.debug("resolve %s → %s", p, spec.id)
        return spec

    def effective_defaults(self) -> ModelDefaults:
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
            return self.pick(configured)
        if slot == ModelSlot.cheap and self.policy.defaults.default:
            return self.pick(self.policy.defaults.default)
        raise _unavailable("", None, "no_default_model", slot=slot.value, key=f"llm.slots.{slot.value}")

    def pick(self, model_id: str) -> ModelSpec:
        """A configured model by its canonical ID, checked available (credential included) before any request."""
        spec = self.catalog.require(model_id)
        availability = self.catalog.availability(spec)
        if availability.ok:
            return spec
        logger.warning("model %s unavailable: %s", model_id, availability.detail)
        raise _unavailable(model_id, spec.provider, availability.detail or "unavailable")


__all__ = ["ModelDefaults", "Router", "RoutingPolicy"]
