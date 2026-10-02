"""冲突（03-domain-model.md §7.1，08-curation.md §2.2）。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Final, Literal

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
    id: str
    channel_id: str
    act_id: str
    candidate_id: str
    existing_fact_id: str
    kind: ConflictKind
    status: ConflictStatus = "open"
    resolution: Resolution | None = None
    note: str | None = None
    materialize_in_act_id: str | None = None
    materialized_termination_id: str | None = None
    created_at: datetime
