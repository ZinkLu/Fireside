"""fireside-mediagen：生成媒体网关：图像 / 音频提供方适配、目录、路由、报价；写同一张账本。

设计：design/10-backend/18-mediagen.md。

全异步（``generate`` / ``quote`` / ``settings.test`` / ``catalog.refresh_availability``）；路由是同步纯计算。
``_providers`` 是包内私有，只由 ``gateway`` 构造。
"""

from fireside_mediagen.config import MediagenConfig
from fireside_mediagen.gateway import MediaGateway, build_media_gateway
from fireside_mediagen.models.catalog import MediaModelCatalog
from fireside_mediagen.models.spec import MediaModelSpec, OptionSpec, PriceRule
from fireside_mediagen.options import validate_options
from fireside_mediagen.purposes import MODALITY_OF, MediaPurpose, Modality, Unit
from fireside_mediagen.quote import MediaQuoteEstimator
from fireside_mediagen.routing import MediaRoutingPolicy
from fireside_mediagen.settings import MediaProviderSettingsService
from fireside_mediagen.types import (
    GeneratedBlob,
    GenerationRequest,
    GenerationResult,
    MediaCallContext,
    MediaQuote,
    MediaQuoteLine,
    MediaUsage,
    Progress,
    Prompt,
    ReferenceInput,
)

__all__ = [
    "MODALITY_OF",
    "GeneratedBlob",
    "GenerationRequest",
    "GenerationResult",
    "MediaCallContext",
    "MediaGateway",
    "MediaModelCatalog",
    "MediaModelSpec",
    "MediaProviderSettingsService",
    "MediaPurpose",
    "MediaQuote",
    "MediaQuoteEstimator",
    "MediaQuoteLine",
    "MediaRoutingPolicy",
    "MediaUsage",
    "MediagenConfig",
    "Modality",
    "OptionSpec",
    "PriceRule",
    "Progress",
    "Prompt",
    "ReferenceInput",
    "Unit",
    "build_media_gateway",
    "validate_options",
]
