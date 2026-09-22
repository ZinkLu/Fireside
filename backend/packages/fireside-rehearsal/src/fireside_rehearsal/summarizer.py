"""幕总结 agent 的接口：报告偏离，不复述剧情（PRD §8.4）。

设定候选的"闸一"（约不约束未来）是语义判断，属于总结 agent 的职责；
"闸二"（归属层）是出处元数据，由写入方（Wikipedia）按 layer_for 记录，不经过 LLM。
"""

from typing import Protocol

from pydantic import BaseModel, Field
from pydantic_ai import Agent

from fireside_rehearsal.act import Attainment


class SummaryOutput(BaseModel):
    """总结三项输出。deviations 是碰撞价值所在，是重点而非附注。"""

    attainment: Attainment = Field(description="方向里的目标：达成 / 部分 / 未达成")
    deviations: list[str] = Field(description="偏离项：达成但用了没想到的方式，或冒出了方向外的东西")
    fact_candidates: list[str] = Field(description="设定候选：本幕新出现的、会约束未来的事实（闸一）")


class SummarizerAgentBuilder(Protocol):
    def __call__(self, model: str | None = None) -> Agent[None, SummaryOutput]: ...
