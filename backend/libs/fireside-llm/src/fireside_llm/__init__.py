"""Provider routing, metering and model discovery."""

from fireside_llm.config import LlmConfig, ModelDefaults
from fireside_llm.counters import llm_call_count
from fireside_llm.gateway import Gateway, build_gateway
from fireside_llm.ledger import UsageLedger
from fireside_llm.models.catalog import ModelCatalog
from fireside_llm.models.spec import Availability, ModelSpec
from fireside_llm.purposes import ModelSlot, Purpose, Tier
from fireside_llm.quote import QuoteEstimator
from fireside_llm.routing import RoutingPolicy
from fireside_llm.secrets import InMemorySecretsStore, SecretsStore, mask
from fireside_llm.settings import ProviderSettingsService, ProviderSettingsUpdate, ProvidersView, ProviderView
from fireside_llm.types import (
    CallContext,
    Message,
    PurposeAggregate,
    Quote,
    QuoteItem,
    QuoteLine,
    QuotePlan,
    Usage,
    UsageAggregate,
    UsageQuery,
    UsageRecord,
)

__all__ = [
    "Availability",
    "CallContext",
    "Gateway",
    "InMemorySecretsStore",
    "LlmConfig",
    "Message",
    "ModelCatalog",
    "ModelSpec",
    "ProviderSettingsService",
    "ProviderSettingsUpdate",
    "ProviderView",
    "ProvidersView",
    "Purpose",
    "PurposeAggregate",
    "Quote",
    "QuoteEstimator",
    "QuoteItem",
    "QuoteLine",
    "QuotePlan",
    "ModelDefaults",
    "ModelSlot",
    "RoutingPolicy",
    "SecretsStore",
    "Tier",
    "Usage",
    "UsageAggregate",
    "UsageQuery",
    "UsageLedger",
    "UsageRecord",
    "build_gateway",
    "llm_call_count",
    "mask",
]
