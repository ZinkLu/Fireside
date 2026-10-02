"""Reminder（03-domain-model.md §8.1；09-insight.md §2.1）。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

ReminderTiming = Literal["pre", "post"]
ReminderKind = Literal["co_presence_relation", "suspended_item", "open_thread", "related_history"]
ReminderStatus = Literal["shown", "dismissed", "used"]
REMINDER_KINDS: tuple[str, ...] = ("co_presence_relation", "suspended_item", "open_thread", "related_history")


def dedup_key(kind: str, fact_ids: Sequence[str], entity_ids: Sequence[str], annotation_id: str | None) -> str:
    """``(kind, sorted(fact_ids) + sorted(entity_ids) + [annotation_id])``；act_id 由表的唯一索引另行约束。"""
    return "|".join([kind, ",".join(sorted(fact_ids)), ",".join(sorted(entity_ids)), annotation_id or ""])


@dataclass(frozen=True, kw_only=True)
class Reminder:
    id: str
    channel_id: str
    act_id: str
    timing: ReminderTiming
    kind: ReminderKind
    text: str
    fact_ids: tuple[str, ...] = ()
    entity_ids: tuple[str, ...] = ()
    annotation_id: str | None = None
    status: ReminderStatus = "shown"
    created_at: datetime

    @property
    def dedup_key(self) -> str:
        return dedup_key(self.kind, self.fact_ids, self.entity_ids, self.annotation_id)
