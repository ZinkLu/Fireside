"""作者批注（03-domain-model.md §6.7）：元数据，非资产；不进 hydration、不进世界真值（INV-4）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

AnnotationKind = Literal["thread", "note"]
AnnotationStatus = Literal["open", "resolved"]


@dataclass(frozen=True, kw_only=True)
class AnnotationRefs:
    event_ids: tuple[str, ...] = ()
    fact_ids: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class Annotation:
    id: str
    channel_id: str
    act_id: str
    kind: AnnotationKind
    text: str
    refs: AnnotationRefs = field(default_factory=AnnotationRefs)
    status: AnnotationStatus = "open"
    resolved_act_id: str | None = None
    created_at: datetime
    updated_at: datetime
