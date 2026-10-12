"""GenerationJob 状态机与 PromptDraft（19-media.md §2.4 / §2.5）。"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Literal, get_args  # Any：仅开放 JSON 载荷

from fireside_kernel.errors import ErrorCode, PreconditionFailed
from fireside_kernel.ids import ActId, ChannelId, EntityId, FactId, GenerationId, MediaAssetId, StylePresetId, WorldId

from fireside_media.domain.binding import Target

logger = logging.getLogger(__name__)

MediaPurposeName = Literal["portrait", "scene", "cover", "bgm", "ambience", "sfx", "voice"]
PURPOSES: frozenset[str] = frozenset(get_args(MediaPurposeName))
IMAGE_PURPOSES: frozenset[str] = frozenset({"portrait", "scene", "cover"})
AUDIO_PURPOSES: frozenset[str] = frozenset({"bgm", "ambience", "sfx", "voice"})

JobStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]
GenerationOrigin = Literal["manual", "voice_line"]  # voice_line = 稿纸配音（§4.9），不进生成记录列表
ACTIVE_STATUSES: frozenset[str] = frozenset({"queued", "running"})
TERMINAL_STATUSES: frozenset[str] = frozenset({"succeeded", "failed", "cancelled"})

TRANSITIONS: Mapping[str, frozenset[str]] = {
    "queued": frozenset({"running", "failed", "cancelled"}),
    "running": frozenset({"succeeded", "failed", "cancelled"}),
    "succeeded": frozenset(),
    "failed": frozenset(),
    "cancelled": frozenset(),
}


def modality_of(purpose: str) -> Literal["image", "audio"]:
    return "image" if purpose in IMAGE_PURPOSES else "audio"


@dataclass(frozen=True, kw_only=True)
class PromptSources:
    entity_ids: tuple[EntityId, ...] = ()
    fact_ids: tuple[FactId, ...] = ()
    act_id: ActId | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"entity_ids": list(self.entity_ids), "fact_ids": list(self.fact_ids), "act_id": self.act_id}

    @staticmethod
    def from_dict(d: Mapping[str, Any] | None) -> PromptSources:
        d = d or {}
        return PromptSources(
            entity_ids=tuple(d.get("entity_ids") or ()), fact_ids=tuple(d.get("fact_ids") or ()), act_id=d.get("act_id")
        )


@dataclass(frozen=True, kw_only=True)
class PromptDraft:
    text: str
    negative: str | None = None
    sources: PromptSources = field(default_factory=PromptSources)
    style_preset_id: StylePresetId | None = None
    polished: bool = False
    user_edited: bool = False
    llm_calls: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "negative": self.negative,
            "sources": self.sources.to_dict(),
            "style_preset_id": self.style_preset_id,
            "polished": self.polished,
            "user_edited": self.user_edited,
            "llm_calls": self.llm_calls,
        }

    @staticmethod
    def from_dict(d: Mapping[str, Any]) -> PromptDraft:
        return PromptDraft(
            text=str(d.get("text") or ""),
            negative=d.get("negative"),
            sources=PromptSources.from_dict(d.get("sources")),
            style_preset_id=d.get("style_preset_id"),
            polished=bool(d.get("polished")),
            user_edited=bool(d.get("user_edited")),
            llm_calls=int(d.get("llm_calls") or 0),
        )


@dataclass(frozen=True, kw_only=True)
class GenPrompt:
    """最终发出的描述（已含画风前后缀）。"""

    text: str
    negative: str | None = None
    seed: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"text": self.text, "negative": self.negative, "seed": self.seed}

    @staticmethod
    def from_dict(d: Mapping[str, Any] | GenPrompt) -> GenPrompt:
        if isinstance(d, GenPrompt):
            return d
        seed = d.get("seed")
        return GenPrompt(
            text=str(d.get("text") or ""),
            negative=d.get("negative") or None,
            seed=int(seed) if seed is not None else None,
        )


@dataclass(frozen=True, kw_only=True)
class BindTo:
    """成功后自动绑定的目标。``portrait`` 时只记 ``entity_id``，不自动覆盖画像（用户点选）。"""

    target: Target | None = None
    slot: str | None = None
    entity_id: EntityId | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "target": self.target.to_dict() if self.target else None,
            "slot": self.slot,
            "entity_id": self.entity_id,
        }

    @staticmethod
    def from_dict(d: Mapping[str, Any] | BindTo | None) -> BindTo | None:
        if d is None or isinstance(d, BindTo):
            return d
        t = d.get("target")
        return BindTo(target=Target.parse(t) if t else None, slot=d.get("slot"), entity_id=d.get("entity_id"))


@dataclass(frozen=True, kw_only=True)
class JobProgress:
    stage: str = "queued"
    done: int = 0
    total: int = 0


@dataclass(frozen=True, kw_only=True)
class JobError:
    code: str
    message: str
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "reason": self.reason, "message": self.message}


@dataclass(frozen=True, kw_only=True)
class GenerationJob:
    id: GenerationId
    world_id: WorldId
    purpose: MediaPurposeName
    prompt: GenPrompt
    draft: PromptDraft | None = None
    style_preset_id: StylePresetId | None = None
    model: str | None = None
    options: dict[str, Any] = field(default_factory=dict)
    count: int = 1
    bind_to: BindTo | None = None
    status: JobStatus = "queued"
    progress: JobProgress = field(default_factory=JobProgress)
    output_asset_ids: tuple[MediaAssetId, ...] = ()
    usage: dict[str, Any] | None = None
    quote: dict[str, Any] | None = None
    error: JobError | None = None
    title_hint: str = ""
    channel_id: ChannelId | None = None  # 账本按剧本归因（稿纸配音）
    origin: GenerationOrigin = "manual"
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    ended_at: datetime | None = None

    @property
    def active(self) -> bool:
        return self.status in ACTIVE_STATUSES

    # ------------------------------------------------------------ 状态机
    def _to(self, status: JobStatus, now: datetime, **changes: object) -> GenerationJob:
        if status not in TRANSITIONS[self.status]:
            logger.warning("illegal generation transition job=%s %s → %s", self.id, self.status, status)
            raise PreconditionFailed(
                ErrorCode.E_VALIDATION,
                "这个生成作业已经结束",
                {"job_id": self.id, "status": self.status, "to": status},
            )
        return replace(self, status=status, updated_at=now, **changes)

    def start(self, now: datetime) -> GenerationJob:
        return self._to(
            "running", now, started_at=now, progress=JobProgress(stage="submitted", done=0, total=self.count)
        )

    def progressed(self, now: datetime, *, stage: str, done: int, total: int) -> GenerationJob:
        if self.status != "running":
            return self
        return replace(self, progress=JobProgress(stage=stage, done=done, total=total), updated_at=now)

    def succeed(
        self, now: datetime, *, output_asset_ids: tuple[MediaAssetId, ...], usage: dict[str, Any] | None
    ) -> GenerationJob:
        n = len(output_asset_ids)
        return self._to(
            "succeeded",
            now,
            ended_at=now,
            output_asset_ids=output_asset_ids,
            usage=usage,
            error=None,
            progress=JobProgress(stage="done", done=n, total=n),
        )

    def fail(
        self, now: datetime, *, code: str, message: str, reason: str | None = None, usage: dict[str, Any] | None = None
    ) -> GenerationJob:
        return self._to(
            "failed",
            now,
            ended_at=now,
            error=JobError(code=code, message=message, reason=reason),
            usage=usage if usage is not None else self.usage,
            progress=replace(self.progress, stage="failed"),
        )

    def cancel(self, now: datetime) -> GenerationJob:
        return self._to("cancelled", now, ended_at=now, progress=replace(self.progress, stage="cancelled"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "world_id": self.world_id,
            "purpose": self.purpose,
            "prompt": self.prompt.to_dict(),
            "draft": self.draft.to_dict() if self.draft else None,
            "style_preset_id": self.style_preset_id,
            "model": self.model,
            "options": dict(self.options),
            "count": self.count,
            "bind_to": self.bind_to.to_dict() if self.bind_to else None,
            "status": self.status,
            "progress": {"stage": self.progress.stage, "done": self.progress.done, "total": self.progress.total},
            "output_asset_ids": list(self.output_asset_ids),
            "usage": self.usage,
            "quote": self.quote,
            "error": self.error.to_dict() if self.error else None,
            "title_hint": self.title_hint,
            "channel_id": self.channel_id,
            "origin": self.origin,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
        }


__all__ = [
    "ACTIVE_STATUSES",
    "AUDIO_PURPOSES",
    "IMAGE_PURPOSES",
    "PURPOSES",
    "TERMINAL_STATUSES",
    "TRANSITIONS",
    "BindTo",
    "GenPrompt",
    "GenerationJob",
    "GenerationOrigin",
    "JobError",
    "JobProgress",
    "JobStatus",
    "MediaPurposeName",
    "PromptDraft",
    "PromptSources",
    "modality_of",
]
