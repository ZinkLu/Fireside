"""模态、用途与计价单位（18-mediagen.md §2）。"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import Final

from fireside_llm.types import Modality as LedgerModality
from fireside_llm.types import UnitKind


class Modality(StrEnum):
    image = "image"
    audio = "audio"


class MediaPurpose(StrEnum):
    portrait = "portrait"
    scene = "scene"
    cover = "cover"
    bgm = "bgm"
    ambience = "ambience"
    sfx = "sfx"
    voice = "voice"


class Unit(StrEnum):
    image = "image"
    second = "second"
    character = "character"
    request = "request"


MODALITY_OF: Final[Mapping[MediaPurpose, Modality]] = {
    MediaPurpose.portrait: Modality.image,
    MediaPurpose.scene: Modality.image,
    MediaPurpose.cover: Modality.image,
    MediaPurpose.bgm: Modality.audio,
    MediaPurpose.ambience: Modality.audio,
    MediaPurpose.sfx: Modality.audio,
    MediaPurpose.voice: Modality.audio,
}

# 用途 → 模型需具备的能力之一（目录里"首个可用模型"按它筛选）
CAPABILITY_OF: Final[Mapping[MediaPurpose, tuple[str, ...]]] = {
    MediaPurpose.portrait: ("text_to_image",),
    MediaPurpose.scene: ("text_to_image",),
    MediaPurpose.cover: ("text_to_image",),
    MediaPurpose.bgm: ("text_to_music",),
    MediaPurpose.ambience: ("text_to_music", "text_to_sfx"),
    MediaPurpose.sfx: ("text_to_sfx",),
    MediaPurpose.voice: ("text_to_speech",),
}

LEDGER_PURPOSE: Final[Mapping[Modality, str]] = {Modality.image: "image_generate", Modality.audio: "audio_generate"}
# 账本（fireside_llm.UsageRecord）用的是 Literal 词表；显式映射，新增成员时类型检查会提醒补全
LEDGER_MODALITY: Final[Mapping[Modality, LedgerModality]] = {Modality.image: "image", Modality.audio: "audio"}
LEDGER_UNIT: Final[Mapping[Unit, UnitKind]] = {
    Unit.image: "image",
    Unit.second: "second",
    Unit.character: "character",
    Unit.request: "request",
}


def as_media_purpose(value: MediaPurpose | str) -> MediaPurpose:
    if isinstance(value, MediaPurpose):
        return value
    try:
        return MediaPurpose(value)
    except ValueError as exc:
        from fireside_kernel.errors import ValidationError

        raise ValidationError(f"未知的素材用途：{value}", {"reason": "unknown_purpose", "purpose": value}) from exc
