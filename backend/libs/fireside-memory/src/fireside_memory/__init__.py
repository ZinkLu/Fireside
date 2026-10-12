"""fireside-memory：hydration、分段蒸馏、独白、预算装填（design/10-backend/06-memory.md）。

依赖：kernel、world、channel、timeline、llm（实现方，调用时导入）。守护：INV-1 / INV-2 / INV-7 / INV-10。
"""

from fireside_memory.application.hydration import HydrationService
from fireside_memory.application.llm_adapters import (
    FALLBACK_MODEL_ID,
    CharTokenCounter,
    GatewayCompactor,
    GatewayDistiller,
    GatewayEmbedder,
    GatewayMonologuer,
    GatewayTokenCounter,
    MemoryGateway,
)
from fireside_memory.config import MemoryConfig
from fireside_memory.domain.budget import Budget, FillResult, fill_budget
from fireside_memory.domain.context import (
    FactView,
    HistoryExcerpt,
    HistoryRecall,
    HydratedContext,
    HydrationEstimate,
    HydrationMeta,
    MemoryBlock,
    ProfileBlock,
)
from fireside_memory.domain.keys import CompactKey, DistillKey, EmbedKey, MonologueKey
from fireside_memory.domain.ports import (
    CacheStore,
    Compactor,
    Distiller,
    Embedder,
    MemoryRepos,
    Monologuer,
    TokenCounter,
)
from fireside_memory.domain.retrieval import cosine, lexical_scores, rank_known_facts
from fireside_memory.domain.segment import EventView, MixedSegmentError, Segment, segmentize

__all__ = [
    "Budget",
    "CacheStore",
    "CharTokenCounter",
    "CompactKey",
    "Compactor",
    "DistillKey",
    "Distiller",
    "EmbedKey",
    "Embedder",
    "EventView",
    "FactView",
    "FillResult",
    "GatewayCompactor",
    "FALLBACK_MODEL_ID",
    "GatewayDistiller",
    "GatewayEmbedder",
    "GatewayMonologuer",
    "GatewayTokenCounter",
    "HistoryExcerpt",
    "HistoryRecall",
    "HydratedContext",
    "HydrationEstimate",
    "HydrationMeta",
    "HydrationService",
    "MemoryBlock",
    "MemoryConfig",
    "MemoryGateway",
    "MemoryRepos",
    "MixedSegmentError",
    "MonologueKey",
    "Monologuer",
    "ProfileBlock",
    "Segment",
    "TokenCounter",
    "cosine",
    "fill_budget",
    "lexical_scores",
    "rank_known_facts",
    "segmentize",
]
