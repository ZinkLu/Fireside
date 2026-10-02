"""裁定配置段（YAML 键 ``adjudication``）。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class AdjudicationConfig(BaseModel):
    engine: str = "generic-d20"
    reveal: Literal["outcome_only", "margin_band", "numbers"] = "margin_band"
    deterministic_dice: bool = False
