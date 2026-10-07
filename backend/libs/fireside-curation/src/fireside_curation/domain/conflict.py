"""冲突（03-domain-model.md §7.1，08-curation.md §2.2）。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Final, Literal

from fireside_kernel.ids import ActId, CandidateId, ChannelId, ConflictId, FactId, TerminationId

ConflictKind = Literal["structural", "semantic"]
ConflictStatus = Literal["open", "resolved"]
ResolutionChoice = Literal["keep_existing", "take_new", "both_as_claim", "both_hold"]
RESOLUTION_CHOICES: Final[frozenset[str]] = frozenset({"keep_existing", "take_new", "both_as_claim", "both_hold"})

# 单值谓词（03-domain-model.md §10）；与 world 的 PredicateRegistry.single_valued 一致
SINGLE_VALUED: Final[frozenset[str]] = frozenset({"located_in", "status_is"})


@dataclass(frozen=True, kw_only=True)
class Resolution:
    choice: ResolutionChoice
    resolved_at: datetime


@dataclass(frozen=True, kw_only=True)
class Conflict:
    id: ConflictId
    channel_id: ChannelId
    act_id: ActId
    candidate_id: CandidateId
    existing_fact_id: FactId
    kind: ConflictKind
    status: ConflictStatus = "open"
    resolution: Resolution | None = None
    note: str | None = None
    materialize_in_act_id: ActId | None = None
    materialized_termination_id: TerminationId | None = None
    created_at: datetime
