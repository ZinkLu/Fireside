"""insight 配置段（YAML: ``insight:``）。剧本设置 ``ChannelSettings.insight`` 的阈值优先；这里是回退缺省。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class InsightConfig(BaseModel):
    suspension_threshold: int = Field(5, ge=1, description="悬置提醒 / 诊断的幕数阈值（Q-014）")
    dead_fact_threshold: int = Field(5, ge=1, description="死设定的幕数阈值")
    compare_max_depth_span: int = Field(300, ge=1, description="对照最多逐幕清点的幕数")
    embedding_merge: bool = Field(False, description="对照时用已缓存的嵌入合并同义语句（绝不发起新的嵌入计算）")
    embedding_merge_threshold: float = Field(0.9, ge=0.0, le=1.0, description="合并等价类的余弦阈值（Q-009）")
    embedding_model: str | None = Field(None, description="读取嵌入缓存时使用的嵌入模型 id")
    fold_align_threshold: float = Field(0.8, ge=0.0, le=1.0, description="折叠对齐的 Jaccard 阈值")
    ooc_classifier_version: str = Field("v1", description="桌外分类缓存键的版本成分")
