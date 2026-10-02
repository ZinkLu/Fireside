"""权限矩阵（03-domain-model.md §4.2）：模式的全部内容。其余包只读字段，从不读 preset（INV-3）。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, kw_only=True)
class PermissionMatrix:
    preset: str = "custom"
    director_channel: bool = True
    narrator: bool = True
    adjudication: bool = False
    ooc_channel: bool = False
    private_channel: bool = True
    direction_kind: Literal["destination", "obstacle"] = "destination"
    agent_persona_kind: Literal["character", "player"] = "character"
    driver_label: str = "导演"
