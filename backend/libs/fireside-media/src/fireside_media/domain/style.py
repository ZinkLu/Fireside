"""StylePreset（世界画风，19-media.md §2.3）。"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any  # Any：仅开放 JSON 载荷

from fireside_kernel.ids import MediaAssetId, StylePresetId, WorldId

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class StylePreset:
    id: StylePresetId
    world_id: WorldId
    name: str
    prompt_prefix: str = ""
    prompt_suffix: str = ""
    negative: str | None = None
    model: str | None = None  # 钉定模型 → MediaCallContext.model_override
    options: dict[str, Any] = field(default_factory=dict)
    reference_asset_ids: tuple[MediaAssetId, ...] = ()
    is_default: bool = False
    created_at: datetime
    updated_at: datetime

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "world_id": self.world_id,
            "name": self.name,
            "prompt_prefix": self.prompt_prefix,
            "prompt_suffix": self.prompt_suffix,
            "negative": self.negative,
            "model": self.model,
            "options": dict(self.options),
            "reference_asset_ids": list(self.reference_asset_ids),
            "is_default": self.is_default,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


STYLE_PATCH_FIELDS: frozenset[str] = frozenset(
    {"name", "prompt_prefix", "prompt_suffix", "negative", "model", "options", "reference_asset_ids"}
)


def merge_options(style: StylePreset | None, options: Mapping[str, Any] | None) -> dict[str, Any]:
    """``style.options ⊕ job.options``：作业显式参数优先。"""
    out: dict[str, Any] = dict(style.options) if style else {}
    out.update(dict(options or {}))
    return out


__all__ = ["STYLE_PATCH_FIELDS", "StylePreset", "merge_options"]
