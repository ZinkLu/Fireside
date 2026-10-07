"""用例返回值（08-curation.md §3.2）。"""

from __future__ import annotations

from dataclasses import dataclass, field

from fireside_kernel.ids import ActId
from fireside_world.domain.model import Fact, FactTermination

from fireside_curation.domain.candidate import FactCandidate
from fireside_curation.domain.conflict import Conflict


@dataclass(frozen=True, kw_only=True)
class AdoptResult:
    candidate: FactCandidate
    draft_act_id: ActId | None = None  # 迟采纳时的目标草稿；草稿期为 None
    draft_opened: bool = False


@dataclass(frozen=True, kw_only=True)
class ResolveResult:
    conflict: Conflict
    candidate: FactCandidate
    draft_act_id: ActId | None = None
    draft_opened: bool = False


@dataclass(frozen=True, kw_only=True)
class PickResult:
    fact: Fact
    draft_act_id: ActId
    draft_opened: bool = False


@dataclass(frozen=True, kw_only=True)
class Materialized:
    facts: list[Fact] = field(default_factory=list)
    terminations: list[FactTermination] = field(default_factory=list)
