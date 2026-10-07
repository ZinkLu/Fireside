"""timeline 实体（03-domain-model.md §5）：幕只含结构；内容在 rehearsal.ActRecord（D-003）。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from fireside_kernel.ids import ActId, BranchId, ChannelId

ActStatus = Literal["draft", "committed", "discarded"]
BranchStatus = Literal["active", "abandoned"]


@dataclass(frozen=True, kw_only=True)
class Scene:
    time: str | None = None
    place: str | None = None
    setting: str | None = None  # int | ext | 自由文本


@dataclass(frozen=True, kw_only=True)
class Act:
    id: ActId
    channel_id: ChannelId
    parent_act_id: ActId | None
    depth: int
    branch_id: BranchId
    status: ActStatus
    title: str | None = None
    scene: Scene | None = None
    created_at: datetime
    committed_at: datetime | None = None


@dataclass(frozen=True, kw_only=True)
class Branch:
    id: BranchId
    channel_id: ChannelId
    name: str
    tip_act_id: ActId | None = None
    forked_from_act_id: ActId | None = None
    draft_act_id: ActId | None = None
    status: BranchStatus = "active"
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class Timeline:
    channel_id: ChannelId
    canon_branch_id: BranchId | None = None
    root_act_id: ActId | None = None


@dataclass(frozen=True, kw_only=True)
class TimelineStructure:
    channel_id: ChannelId
    canon_branch_id: BranchId | None
    root_act_id: ActId | None
    roots: list[ActId]
    branches: list[Branch]
    acts: list[Act]
