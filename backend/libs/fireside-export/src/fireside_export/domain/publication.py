"""本地作品与不可变快照版本；来源只是记录，不依赖源资料存活。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from fireside_kernel.ids import ActId, BranchId, ChannelId, WorkId, WorkVersionId, WorldId

from fireside_export.domain.job import ExportKind


@dataclass(frozen=True, kw_only=True)
class Work:
    id: WorkId
    kind: ExportKind
    title: str
    description: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class WorkVersion:
    id: WorkVersionId
    work_id: WorkId
    number: int
    status: Literal["published", "withdrawn"]
    created_at: datetime
    world_id: WorldId
    branch_id: BranchId | None
    to_act_id: ActId | None
    acts_count: int
    fingerprint: str
    document_ref: str
    bundle_ref: str
    reading_ref: str
    withdrawn_at: datetime | None = None


@dataclass(frozen=True, kw_only=True)
class WorkSource:
    world_id: WorldId | None = None
    branch_id: BranchId | None = None
    to_act_id: ActId | None = None


@dataclass(frozen=True, kw_only=True)
class WorkUse:
    world_id: WorldId
    channel_id: ChannelId
    branch_id: BranchId
    act_id: ActId
    source_version_id: WorkVersionId
