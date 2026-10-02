"""channel 配置段（YAML: ``channel:``）。降级摘要词表可配置（Q-002）。"""

from __future__ import annotations

from pydantic import BaseModel, Field

from fireside_channel.domain.rules import ACTION_PHRASES, CUE_WORDS


class ChannelConfig(BaseModel):
    action_phrases: list[str] = Field(default_factory=lambda: list(ACTION_PHRASES), description="降级摘要动作短语")
    cue_words: list[str] = Field(default_factory=lambda: list(CUE_WORDS), description="降级摘要神态词")
