"""路由（18-mediagen.md §4.3）：用途 → 模型。

1. ``ctx.model_override``（StylePreset 钉的模型）；
2. 世界级覆盖 ``ctx.purpose_model_overrides`` ⊕ 全局 ``purpose_model``；
3. ``prefer_local`` ∧ 存在可用的同模态本地模型 → 用它；
4. 配置的模型（空串 → 目录中首个可用且具备该用途能力的模型）；不可用 → fallbacks 链；
5. 无可用 → ``E_PROVIDER_UNAVAILABLE(details={provider, model, modality})``。
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field

from fireside_kernel.errors import ErrorCode, ProviderError, ValidationError

from fireside_mediagen.config import TEST_AUDIO_MODEL, TEST_IMAGE_MODEL, TEST_SPEECH_MODEL, MediagenConfig
from fireside_mediagen.models.catalog import MediaModelCatalog
from fireside_mediagen.models.spec import MediaModelSpec
from fireside_mediagen.purposes import CAPABILITY_OF, MODALITY_OF, MediaPurpose, Modality, as_media_purpose
from fireside_mediagen.types import MediaCallContext

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class MediaRoutingPolicy:
    purpose_model: Mapping[MediaPurpose, str] = field(default_factory=dict)
    prefer_local: bool = True
    fallbacks: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    test_mode: bool = False

    @classmethod
    def from_config(cls, cfg: MediagenConfig) -> MediaRoutingPolicy:
        return cls(
            purpose_model={MediaPurpose(k): v for k, v in cfg.routing.purpose_model.items()},
            prefer_local=cfg.routing.prefer_local,
            fallbacks={k: tuple(v) for k, v in cfg.routing.fallbacks.items()},
            test_mode=cfg.test_mode,
        )


def _unavailable(model: str, provider: str | None, modality: Modality, reason: str) -> ProviderError:
    return ProviderError(
        ErrorCode.E_PROVIDER_UNAVAILABLE,
        "没有可用的生成服务：添加 ComfyUI、配置 API 密钥，或使用离线测试提供方",
        provider=provider,
        model=model,
        modality=modality.value,
        reason=reason,
    )


def supports(spec: MediaModelSpec, purpose: MediaPurpose) -> bool:
    caps = CAPABILITY_OF[purpose]
    if spec.modality != MODALITY_OF[purpose]:
        return False
    return not spec.capabilities or any(c in spec.capabilities for c in caps)


class MediaRouter:
    def __init__(self, policy: MediaRoutingPolicy, catalog: MediaModelCatalog) -> None:
        self.policy = policy
        self.catalog = catalog

    def resolve(self, purpose: MediaPurpose | str, ctx: MediaCallContext) -> MediaModelSpec:
        p = as_media_purpose(purpose)
        modality = MODALITY_OF[p]
        if self.policy.test_mode and not (ctx.model_override or "").startswith("test:"):
            test_model = TEST_IMAGE_MODEL if modality == Modality.image else TEST_AUDIO_MODEL
            spec = self.catalog.require(TEST_SPEECH_MODEL if p == MediaPurpose.voice else test_model)
            logger.debug("media resolve %s → %s (test mode)", p, spec.id)
            return spec
        if ctx.model_override:
            spec = self._pick(ctx.model_override, p)
            logger.debug("media resolve %s → %s (model_override)", p, spec.id)
            return spec
        if self.policy.prefer_local:
            local = self._first_available(p, local_only=True)
            if local is not None:
                logger.debug("media resolve %s → %s (prefer_local)", p, local.id)
                return local
        overrides = ctx.purpose_model_overrides or {}
        model_id = overrides.get(p.value) or self.policy.purpose_model.get(p, "")
        if model_id:
            spec = self._pick(model_id, p)
            logger.debug("media resolve %s → %s (configured)", p, spec.id)
            return spec
        spec = self._first_available(p, local_only=False)
        if spec is None:
            logger.warning("no media model available for purpose %s", p)
            raise _unavailable("", None, modality, "no_model_available")
        logger.debug("media resolve %s → %s (first available)", p, spec.id)
        return spec

    def _first_available(self, purpose: MediaPurpose, *, local_only: bool) -> MediaModelSpec | None:
        for spec in self.catalog.specs(MODALITY_OF[purpose]):
            if spec.provider == "test" and not self.policy.test_mode:
                continue  # test 模型只在显式选择或 test 模式下使用
            if local_only and not spec.local:
                continue
            if supports(spec, purpose) and self.catalog.availability(spec).ok:
                return spec
        return None

    def _pick(self, model_id: str, purpose: MediaPurpose) -> MediaModelSpec:
        spec = self.catalog.require(model_id)
        if spec.modality != MODALITY_OF[purpose]:
            raise ValidationError(
                f"所选的 {model_id} 不能用于这个用途",
                {"reason": "modality_mismatch", "model": model_id, "purpose": purpose.value},
            )
        if not supports(spec, purpose):
            raise ValidationError(
                f"所选的 {model_id} 不能用于这个用途",
                {"reason": "capability_mismatch", "model": model_id, "purpose": purpose.value},
            )
        av = self.catalog.availability(spec)
        if av.ok:
            return spec
        for alt in self.policy.fallbacks.get(model_id, ()):
            alt_spec = self.catalog.get(alt)
            if alt_spec is not None and supports(alt_spec, purpose) and self.catalog.availability(alt_spec).ok:
                logger.warning("media model %s unavailable (%s); falling back to %s", model_id, av.detail, alt)
                return alt_spec
        logger.warning("media model %s unavailable (%s), no usable fallback", model_id, av.detail)
        raise _unavailable(model_id, spec.provider, spec.modality, av.detail or "unavailable")
