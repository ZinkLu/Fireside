"""rehearsal 配置段（YAML: ``rehearsal:``）。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class RehearsalConfig(BaseModel):
    parallel_limit: int = Field(default=2, description="活动分支上限（policy.parallel_limit；剧本设置可覆盖）")
    quote_before_run: bool = True
    digest_fact_limit: int = Field(default=40, description="StateDigest 中最多列出的生效设定条数")
    digest_recent_summaries: int = 3
    reserve_for_output: int = 1024
    deterministic_dice: bool = Field(default=False, description="调试：裁定骰子种子取自 run_id + seq")
    max_rounds: int = 20
