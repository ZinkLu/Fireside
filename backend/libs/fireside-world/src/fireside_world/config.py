"""world 配置段（YAML: ``world:``）。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class PredicateConfig(BaseModel):
    name: str
    label_zh: str
    single_valued: bool = False
    object_kind: Literal["entity", "literal", "either"] = "either"


class WorldConfig(BaseModel):
    extra_predicates: list[PredicateConfig] = Field(default_factory=list, description="扩展谓词（须登记术语表）")
