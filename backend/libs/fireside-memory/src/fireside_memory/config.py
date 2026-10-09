"""memory 配置段（YAML: ``memory:``）。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class MemoryConfig(BaseModel):
    prewarm: bool = Field(True, description="幕定稿后预蒸馏该幕各段")
    prompt_version: str = Field("v1", description="蒸馏 / 独白 / 压缩提示词版本；升级即令旧缓存自然失效")
    retrieval: Literal["lexical", "embedding"] = Field("lexical", description="已知设定排序：嵌入或词法回退")
    retrieval_top_k: int = Field(256, ge=1, le=5000, description="检索相关设定上限；自身设定始终另外保留")
    query_recent_events: int = Field(8, ge=0, description="检索查询取当前幕最近几条事件")
    history_recall_tokens: int = Field(
        2048, ge=0, description="历史原文补充的token上限，包含来源与覆盖说明；0关闭，只用装填后余量"
    )
    history_recall_limit: int = Field(12, ge=1, le=100, description="历史原文补充最多保留几条完整事件")
    draft_estimate_ratio: float = Field(0.3, ge=0.0, le=1.0, description="estimate：未蒸馏段按原文 token × 该比例估")
    distill_max_tokens: int = Field(600, ge=16)
    monologue_max_tokens: int = Field(600, ge=16)
    compact_max_tokens: int = Field(800, ge=16)
    temperature: float = Field(0.2, ge=0.0, le=2.0)
    derived_failure: Literal["raise", "fallback"] = Field(
        "raise",
        description="蒸馏/独白/压缩被拒收或提供方不可用时的处置：raise=抛错中止；fallback=回退到未加工的原文（蒸馏→段原文，独白→蒸馏文本，压缩→原文拼接），保真不受损但记忆质量降级",
    )
    inner_thoughts_limit: int = Field(5, ge=0, le=50, description="hydrate 带上本角色最近几条内心独白（0 = 不带）")
