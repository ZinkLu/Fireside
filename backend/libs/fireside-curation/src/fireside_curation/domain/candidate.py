"""设定候选（03-domain-model.md §6.6，08-curation.md §2.1–2.3）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from fireside_kernel.triple import Triple
from fireside_world.domain.model import AuthorRole, Knowledge, Layer, Presentation

CandidateStatus = Literal["pending", "adopted", "discarded", "conflicted"]


@dataclass(frozen=True, kw_only=True)
class CandidateDraft:
    """SummaryAgent 的产出，尚未落库。``source_event_ids`` 必须非空，否则该草稿被拒。"""

    statement: str
    structured: Triple | None = None
    gate1_reason: str = ""
    source_event_ids: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class Decision:
    """草稿期的决定：定稿时物化；``materialize_in_act_id`` 是物化时的出生幕。"""

    layer: Layer
    knowledge: Knowledge = field(default_factory=Knowledge)
    presentation: Presentation = "boxed"
    materialize_in_act_id: str
    decided_at: datetime


@dataclass(frozen=True, kw_only=True)
class FactCandidate:
    id: str
    act_id: str
    channel_id: str
    world_id: str
    statement: str
    structured: Triple | None = None
    gate1_reason: str = ""
    source_event_ids: tuple[str, ...] = ()
    author_role: AuthorRole
    default_layer: Layer
    default_known_by: tuple[str, ...] = ()
    status: CandidateStatus = "pending"
    conflict_ids: tuple[str, ...] = ()
    duplicate_of_fact_id: str | None = None
    decision: Decision | None = None
    materialized_fact_id: str | None = None
    created_at: datetime
    decided_at: datetime | None = None

    @property
    def materialize_in_act_id(self) -> str | None:
        return self.decision.materialize_in_act_id if self.decision else None
