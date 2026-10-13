"""预设表与约束校验。INV-3：``"screenwriter"`` / ``"trpg"`` 字面量只允许出现在本文件与 server DTO。"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Literal

from fireside_kernel.errors import ErrorCode, PreconditionFailed

from fireside_channel.domain.permissions.matrix import PermissionMatrix

logger = logging.getLogger(__name__)

Preset = Literal["screenwriter", "trpg", "custom"]
DEFAULT_PRESET = "screenwriter"

PRESETS: dict[str, PermissionMatrix] = {
    "screenwriter": PermissionMatrix(
        preset="screenwriter",
        director_channel=True,
        narrator=True,
        adjudication=False,
        ooc_channel=False,
        private_channel=True,
        direction_kind="destination",
        agent_persona_kind="character",
        driver_label="导演",
    ),
    "trpg": PermissionMatrix(
        preset="trpg",
        director_channel=False,
        narrator=True,
        adjudication=True,
        ooc_channel=True,
        private_channel=True,
        direction_kind="obstacle",
        agent_persona_kind="player",
        driver_label="GM",
    ),
}

BEHAVIOUR_FIELDS = (
    "director_channel",
    "narrator",
    "adjudication",
    "ooc_channel",
    "private_channel",
    "direction_kind",
    "agent_persona_kind",
)


def derive_preset(m: PermissionMatrix) -> str:
    for name, p in PRESETS.items():
        if all(getattr(m, f) == getattr(p, f) for f in BEHAVIOUR_FIELDS):
            return name
    return "custom"


def validate(m: PermissionMatrix) -> None:
    if m.preset not in (*PRESETS, "custom"):
        raise PreconditionFailed(ErrorCode.E_PERMISSION_MATRIX, f"未知的模式：{m.preset}")
    if m.preset != "custom":
        base = PRESETS[m.preset]
        diff = [f for f in BEHAVIOUR_FIELDS if getattr(m, f) != getattr(base, f)]
        if diff:
            raise PreconditionFailed(
                ErrorCode.E_PERMISSION_MATRIX, "功能与预设不一致；改动功能请以自定义保存", {"fields": diff}
            )
    if m.direction_kind == "obstacle" and m.director_channel:
        raise PreconditionFailed(ErrorCode.E_PERMISSION_MATRIX, "方向为障碍时不能启用幕前指令")


def normalize(m: PermissionMatrix) -> PermissionMatrix:
    validate(m)
    out = replace(m, preset=derive_preset(m))
    logger.debug("permission matrix normalized preset=%s", out.preset)
    return out


def from_preset(name: str) -> PermissionMatrix:
    if name not in PRESETS:
        raise PreconditionFailed(ErrorCode.E_PERMISSION_MATRIX, f"未知的模式：{name}")
    return PRESETS[name]


def allows(m: PermissionMatrix, sub_channel_kind: str) -> bool:
    return {
        "private": m.private_channel,
        "director": m.director_channel,
        "adjudication": m.adjudication,
        "ooc": m.ooc_channel,
    }.get(sub_channel_kind, False)
