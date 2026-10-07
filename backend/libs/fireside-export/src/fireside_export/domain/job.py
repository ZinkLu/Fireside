"""ExportJob / ExportOptions（10-export.md §2.1 / §2.2）。"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Literal

from fireside_kernel.ids import ActId, BranchId, ChannelId, ExportId, WorldId

ExportKind = Literal["module", "script"]
ExportStatus = Literal["queued", "rendering", "ready", "failed"]
IncludeMedia = Literal["none", "uploaded_only", "all"]

FORMATS: tuple[str, ...] = ("json", "bundle", "markdown", "html", "pdf", "foundry")
SYNC_FORMATS: frozenset[str] = frozenset({"json", "bundle", "markdown", "html"})


@dataclass(frozen=True, kw_only=True)
class ExportOptions:
    include_author_notes: bool = True
    include_ooc: bool = False
    reveal_private_scenes: bool = True
    gm_notes: bool = True
    include_usage: bool = True
    prose_polish: bool = False
    include_media: IncludeMedia | None = None  # None → 按格式取缺省（foundry: uploaded_only，其余 all）
    locale: str = "zh-CN"

    def media_for(self, fmt: str) -> IncludeMedia:
        if self.include_media is not None:
            return self.include_media
        return "uploaded_only" if fmt == "foundry" else "all"


@dataclass(frozen=True, kw_only=True)
class ExportTarget:
    world_id: WorldId | None = None
    branch_id: BranchId | None = None


@dataclass(frozen=True, kw_only=True)
class ArtifactInfo:
    mime: str
    size_bytes: int
    filename: str


@dataclass(frozen=True, kw_only=True)
class ExportSnapshot:
    branch_tip_act_id: ActId | None = None
    world_updated_at: datetime | None = None
    llm_calls: int = 0
    polish_note: str | None = None


@dataclass(frozen=True, kw_only=True)
class ExportError:
    code: str
    message: str
    renderer: str | None = None


@dataclass(frozen=True, kw_only=True)
class ExportJob:
    id: ExportId
    kind: ExportKind
    target: ExportTarget
    format: str
    options: ExportOptions = field(default_factory=ExportOptions)
    status: ExportStatus = "queued"
    world_id: WorldId | None = None
    channel_id: ChannelId | None = None
    document_ref: str | None = None
    artifact_ref: str | None = None
    artifact: ArtifactInfo | None = None
    snapshot: ExportSnapshot = field(default_factory=ExportSnapshot)
    error: ExportError | None = None
    created_at: datetime
    updated_at: datetime
    ready_at: datetime | None = None

    # ---------------------------------------------------------- 状态转移
    def rendering(self, now: datetime) -> ExportJob:
        return replace(self, status="rendering", error=None, updated_at=now)

    def ready(
        self, now: datetime, *, artifact_ref: str, artifact: ArtifactInfo, snapshot: ExportSnapshot | None = None
    ) -> ExportJob:
        return replace(
            self,
            status="ready",
            artifact_ref=artifact_ref,
            artifact=artifact,
            snapshot=snapshot or self.snapshot,
            error=None,
            updated_at=now,
            ready_at=now,
        )

    def failed(self, now: datetime, *, code: str, message: str, renderer: str | None = None) -> ExportJob:
        return replace(
            self, status="failed", error=ExportError(code=code, message=message, renderer=renderer), updated_at=now
        )
