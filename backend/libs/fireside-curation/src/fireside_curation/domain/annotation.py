"""作者批注（03-domain-model.md §6.7）：元数据，非资产；不进 hydration、不进世界真值（INV-4）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from fireside_kernel.ids import ActId, AnnotationId, ChannelId, EventId, FactId

AnnotationKind = Literal["thread", "note"]
AnnotationStatus = Literal["open", "resolved"]


@dataclass(frozen=True, kw_only=True)
class AnnotationRefs:
    event_ids: tuple[EventId, ...] = ()
    fact_ids: tuple[FactId, ...] = ()


@dataclass(frozen=True, kw_only=True)
class Annotation:
    id: AnnotationId
    channel_id: ChannelId
    act_id: ActId
    kind: AnnotationKind
    text: str
    refs: AnnotationRefs = field(default_factory=AnnotationRefs)
    status: AnnotationStatus = "open"
    resolved_act_id: ActId | None = None
    created_at: datetime
    updated_at: datetime
