"""线型派生（03-domain-model.md §5.3）。"""

from __future__ import annotations

from typing import Literal

from fireside_kernel.ids import BranchId

from fireside_timeline.domain.model import Branch

LineKind = Literal["canon", "parallel", "aside"]


def line_kind(b: Branch, canon_branch_id: BranchId | None) -> LineKind:
    if b.id == canon_branch_id:
        return "canon"
    if b.status == "abandoned" and b.draft_act_id is None:
        return "aside"
    return "parallel"
