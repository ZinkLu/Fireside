"""声线与配音（19-media.md §2.7 / §2.8 / §4.9）。

- ``VoiceProfile``：一个声音的设定——世界的旁白（``entity_id = None``）或一个人物。模型、参数（声音、语速、
  风格说明……按模型的选项表校验）、试听台词与采用的试听素材。
- ``VoiceLine``：一条稿纸记录（事件）的配音：当前音频素材 + 渲染时用的设定摘要（``signature``）+ 作业状态。
  事件不可变，所以"过期"只来自声线改动：``signature`` 与按现在声线算出的摘要不同。
- 哪些记录要配音、念什么，是纯函数（``line_text``）：旁白与动作由旁白念（动作补上行动者的名字），台词由说话的人念。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Literal, get_args  # Any：仅开放 JSON 载荷（模型参数）

from fireside_kernel.errors import ErrorCode, PreconditionFailed
from fireside_kernel.ids import (
    ActId,
    ChannelId,
    EntityId,
    EventId,
    GenerationId,
    MediaAssetId,
    VoiceProfileId,
    WorldId,
)

from fireside_media.domain.generation import JobError

logger = logging.getLogger(__name__)

NARRATOR = "narrator"  # 旁白声线的目标键

VoiceLineStatus = Literal["idle", "queued", "running", "failed"]
VOICE_LINE_STATUSES: frozenset[str] = frozenset(get_args(VoiceLineStatus))
ACTIVE_LINE_STATUSES: frozenset[str] = frozenset({"queued", "running"})

VoiceMode = Literal["missing", "stale", "all"]
VOICE_MODES: frozenset[str] = frozenset(get_args(VoiceMode))

#: 会配音的记录类型；子 channel 里只有私聊会配（幕前指令 / 裁定过程 / 桌外不在戏内）
VOICED_EVENT_KINDS: frozenset[str] = frozenset({"narration", "speech", "action"})
UNVOICED_SUB_CHANNEL_KINDS: frozenset[str] = frozenset({"director", "adjudication", "ooc"})
MAX_LINE_CHARS = 2000

_QUOTES = "“”\"「」『』‘’'"
_PARENTHETICAL = re.compile(r"[（(][^（()）]*[)）]")
_SPACES = re.compile(r"\s+")


@dataclass(frozen=True, kw_only=True)
class VoiceSettings:
    """渲染一条配音所需的全部设定；``model = None`` 按路由选模型。"""

    model: str | None = None
    options: dict[str, Any] = field(default_factory=dict)  # 透传给生成网关的模型参数（键随模型而变）

    def signature(self, text: str) -> str:
        """(模型, 参数, 文本) 的摘要：判断已有配音是否还对得上现在的声线。"""
        raw = json.dumps(
            {"model": self.model or "", "options": self.options, "text": text},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()


DEFAULT_SETTINGS = VoiceSettings()


@dataclass(frozen=True, kw_only=True)
class VoiceProfile:
    id: VoiceProfileId
    world_id: WorldId
    entity_id: EntityId | None = None  # None = 旁白
    model: str | None = None
    options: dict[str, Any] = field(default_factory=dict)  # 透传给生成网关的模型参数（键随模型而变）
    sample_text: str = ""
    sample_asset_id: MediaAssetId | None = None
    created_at: datetime
    updated_at: datetime

    @property
    def target_key(self) -> str:
        return self.entity_id or NARRATOR

    @property
    def settings(self) -> VoiceSettings:
        return VoiceSettings(model=self.model, options=dict(self.options))

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "world_id": self.world_id,
            "entity_id": self.entity_id,
            "model": self.model,
            "options": dict(self.options),
            "sample_text": self.sample_text,
            "sample_asset_id": self.sample_asset_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass(frozen=True, kw_only=True)
class VoiceLine:
    """一条记录的配音。状态描述最近一次作业；``asset_id`` 是当前可播放的配音（重配期间旧配音仍可播放）。"""

    event_id: EventId
    world_id: WorldId
    channel_id: ChannelId
    act_id: ActId
    speaker_entity_id: EntityId | None = None  # None = 旁白念
    status: VoiceLineStatus = "idle"
    asset_id: MediaAssetId | None = None
    duration_ms: int | None = None
    signature: str | None = None  # 当前配音的设定摘要
    pending_signature: str | None = None  # 正在渲染的设定摘要
    generation_id: GenerationId | None = None
    error: JobError | None = None
    created_at: datetime
    updated_at: datetime

    @property
    def active(self) -> bool:
        return self.status in ACTIVE_LINE_STATUSES

    def queue(self, now: datetime, *, speaker_entity_id: EntityId | None) -> VoiceLine:
        if self.active:
            return self
        return replace(
            self,
            status="queued",
            speaker_entity_id=speaker_entity_id,
            error=None,
            pending_signature=None,
            updated_at=now,
        )

    def start(self, now: datetime, *, generation_id: GenerationId, signature: str) -> VoiceLine:
        if self.status != "queued":
            raise PreconditionFailed(
                ErrorCode.E_VALIDATION, "这条配音不在排队", {"event_id": self.event_id, "status": self.status}
            )
        return replace(self, status="running", generation_id=generation_id, pending_signature=signature, updated_at=now)

    def done(self, now: datetime, *, asset_id: MediaAssetId, duration_ms: int | None) -> VoiceLine:
        return replace(
            self,
            status="idle",
            asset_id=asset_id,
            duration_ms=duration_ms,
            signature=self.pending_signature,
            pending_signature=None,
            error=None,
            updated_at=now,
        )

    def fail(self, now: datetime, *, code: str, message: str, reason: str | None = None) -> VoiceLine:
        return replace(
            self,
            status="failed",
            pending_signature=None,
            error=JobError(code=code, message=message, reason=reason),
            updated_at=now,
        )

    def cancel(self, now: datetime) -> VoiceLine:
        if self.status != "queued":
            return self
        return replace(self, status="idle", updated_at=now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "world_id": self.world_id,
            "channel_id": self.channel_id,
            "act_id": self.act_id,
            "speaker_entity_id": self.speaker_entity_id,
            "status": self.status,
            "asset_id": self.asset_id,
            "duration_ms": self.duration_ms,
            "generation_id": self.generation_id,
            "error": self.error.to_dict() if self.error else None,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass(frozen=True, kw_only=True)
class ScriptLine:
    """一条要配音的稿纸记录（由事件推导的纯值）：谁念、念什么、谁看得见。"""

    event_id: EventId
    channel_id: ChannelId
    act_id: ActId
    seq: int
    kind: str
    speaker_entity_id: EntityId | None  # None = 旁白念
    speaker_name: str
    text: str
    audience_seat_ids: tuple[str, ...]


def _clean(text: str) -> str:
    return _SPACES.sub(" ", text).strip()


def line_text(kind: str, text: str, *, actor_name: str | None = None) -> str | None:
    """配音念的文本；``None`` = 这条不配音。

    - 台词：去掉首尾引号与括号里的舞台提示（"（低声）你来了" → "你来了"）；
    - 动作：由旁白念，主语省略时补上行动者的名字（"推开门" → "周衡推开门"）；
    - 旁白：原文。
    """
    if kind not in VOICED_EVENT_KINDS:
        return None
    out = _clean(text)
    if kind == "speech":
        out = _clean(_PARENTHETICAL.sub(" ", out)).strip(_QUOTES + " ")
    elif kind == "action" and actor_name and not out.startswith(actor_name):
        out = f"{actor_name}{out}"
    if not out:
        return None
    return out[:MAX_LINE_CHARS]


def voiced_by_character(kind: str) -> bool:
    """台词由说话的人念；旁白与动作由旁白念。"""
    return kind == "speech"


def is_voiceable(kind: str, sub_channel_kind: str | None) -> bool:
    return kind in VOICED_EVENT_KINDS and sub_channel_kind not in UNVOICED_SUB_CHANNEL_KINDS


def wants_voice(line: VoiceLine | None, expected_signature: str, mode: VoiceMode) -> bool:
    """按模式决定一条记录要不要（重新）配音；排队中 / 生成中的不重复排。"""
    if line is not None and line.active:
        return False
    if mode == "all" or line is None or line.asset_id is None:
        return True
    return mode == "stale" and line.signature != expected_signature


__all__ = [
    "ACTIVE_LINE_STATUSES",
    "DEFAULT_SETTINGS",
    "MAX_LINE_CHARS",
    "NARRATOR",
    "UNVOICED_SUB_CHANNEL_KINDS",
    "VOICED_EVENT_KINDS",
    "VOICE_LINE_STATUSES",
    "VOICE_MODES",
    "ScriptLine",
    "VoiceLine",
    "VoiceLineStatus",
    "VoiceMode",
    "VoiceProfile",
    "VoiceSettings",
    "is_voiceable",
    "line_text",
    "voiced_by_character",
    "wants_voice",
]
