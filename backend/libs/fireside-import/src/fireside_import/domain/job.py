"""ImportJob / ImportItem / Chunk（11-import.md §2）。"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Literal

from fireside_kernel.ids import ActId, BranchId, ChannelId, EntityId, FactId, ImportId, ImportItemId, WorldId
from fireside_kernel.triple import Triple
from fireside_world.domain.model import EntityKind, EntityStatus, Layer, Presentation, ProfilePatch, Scope

ImportKind = Literal["module", "rulebook", "script"]
ImportMode = Literal["new_world", "merge", "new_channel"]
ImportStatus = Literal["uploaded", "parsing", "proposed", "accepting", "done", "failed"]
#: 规则书导入的原始资料类型：决定抽取提示，以及切块时是否识别纯文本章节标题（只有小说识别）。
SourceKind = Literal["rulebook", "novel"]
ItemKind = Literal["entity", "fact"]
ItemStatus = Literal["proposed", "accepted", "rejected", "conflicted"]
ItemReason = Literal["duplicate", "user", "conflict_kept_existing", "schema"]
ChunkStatus = Literal["pending", "done", "failed"]


@dataclass(frozen=True, kw_only=True)
class ImportSource:
    filename: str
    mime: str = "application/octet-stream"
    size_bytes: int = 0
    sha256: str = ""
    stored_ref: str | None = None


@dataclass(frozen=True, kw_only=True)
class ImportStats:
    chunks_total: int = 0
    chunks_done: int = 0
    chunks_failed: int = 0
    items_proposed: int = 0
    items_accepted: int = 0
    items_rejected: int = 0
    items_conflicted: int = 0
    entities_created: int = 0
    facts_created: int = 0
    assets_restored: int = 0
    assets_missing: int = 0
    extract_calls: int = 0


@dataclass(frozen=True, kw_only=True)
class ImportCursor:
    next_chunk_index: int = 0


@dataclass(frozen=True, kw_only=True)
class PolicySnapshot:
    allow_pdf: bool = False
    source_kind: SourceKind = "rulebook"


@dataclass(frozen=True, kw_only=True)
class ImportError_:  # noqa: N801 - 避免与内建 ImportError 同名
    code: str
    message: str
    chunk_index: int | None = None


@dataclass(frozen=True, kw_only=True)
class SelfCheck:
    """剧本导入的免费自检（PRD §11.2）：信息流向无法解释的地方。"""

    unexplained: tuple[str, ...] = ()
    known: dict[str, tuple[str, ...]] = field(default_factory=dict)  # 信息键 → 曾在受众中的人物名


@dataclass(frozen=True, kw_only=True)
class ImportJob:
    id: ImportId
    kind: ImportKind
    mode: ImportMode
    source: ImportSource
    status: ImportStatus = "uploaded"
    world_id: WorldId | None = None
    channel_id: ChannelId | None = None
    branch_id: BranchId | None = None
    title: str | None = None
    stats: ImportStats = field(default_factory=ImportStats)
    cursor: ImportCursor = field(default_factory=ImportCursor)
    policy_snapshot: PolicySnapshot = field(default_factory=PolicySnapshot)
    error: ImportError_ | None = None
    hint: str | None = None
    self_check: SelfCheck | None = None
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None = None

    def with_stats(self, now: datetime, **delta: int) -> ImportJob:
        st = replace(self.stats, **{k: getattr(self.stats, k) + v for k, v in delta.items()})
        return replace(self, stats=st, updated_at=now)

    def to(self, status: ImportStatus, now: datetime) -> ImportJob:
        fin = now if status in ("done", "failed") else None
        return replace(self, status=status, updated_at=now, finished_at=fin or self.finished_at)

    def failed(self, now: datetime, code: str, message: str, chunk_index: int | None = None) -> ImportJob:
        return replace(
            self,
            status="failed",
            error=ImportError_(code=code, message=message, chunk_index=chunk_index),
            updated_at=now,
            finished_at=now,
        )


@dataclass(frozen=True, kw_only=True)
class ProposedEntity:
    source_id: str | None = None
    kind: EntityKind
    name: str
    aliases: tuple[str, ...] = ()
    summary: str = ""
    attributes: dict[str, Any] = field(default_factory=dict)  # 实体属性：开放结构（world.Entity.attributes 同形）
    profile: ProfilePatch | None = None  # 仅人物；落库时作为新档案的初值
    status: EntityStatus = "active"


@dataclass(frozen=True, kw_only=True)
class StructuredByName:
    subject_name: str
    predicate: str
    object_name: str | None = None
    literal: str | None = None
    qualifier: str | None = None


@dataclass(frozen=True, kw_only=True)
class ProposedFact:
    source_id: str | None = None
    statement: str
    structured: Triple | None = None  # 已解析为实体 id（模组合并）
    structured_by_name: StructuredByName | None = None  # 接受时按名字解析（规则书 / 剧本）
    scope: Scope = "common"
    known_by: tuple[EntityId, ...] = ()  # 实体 id
    known_by_names: tuple[str, ...] = ()
    presentation: Presentation | None = None
    tags: tuple[str, ...] = ()
    layer: Layer = "world"
    channel_id: ChannelId | None = None
    born_act_id: ActId | None = None


@dataclass(frozen=True, kw_only=True)
class ItemConflict:
    existing_fact_id: FactId
    kind: str = "structural"


@dataclass(frozen=True, kw_only=True)
class ImportItem:
    id: ImportItemId
    job_id: ImportId
    kind: ItemKind
    entity: ProposedEntity | None = None
    fact: ProposedFact | None = None
    chunk_index: int | None = None
    source_excerpt: str | None = None
    dedupe_key: str
    status: ItemStatus = "proposed"
    reason: ItemReason | None = None
    conflict: ItemConflict | None = None
    created_ref: str | None = None
    created_at: datetime

    @property
    def source_id(self) -> str | None:
        p = self.entity or self.fact
        return p.source_id if p else None


@dataclass(frozen=True, kw_only=True)
class ItemCounts:
    """一次导入里各状态的审阅项数。"""

    proposed: int = 0
    accepted: int = 0
    rejected: int = 0
    conflicted: int = 0

    @property
    def open(self) -> int:
        """还等人裁决的条数（proposed + conflicted）。"""
        return self.proposed + self.conflicted


@dataclass(frozen=True, kw_only=True)
class Chunk:
    job_id: ImportId
    index: int
    section_path: tuple[str, ...] = ()
    text: str
    sha256: str
    status: ChunkStatus = "pending"
    error: str | None = None
