"""幕总结 agent 的接口：报告偏离，不复述剧情（PRD §8.4）。

设定候选的"闸一"（约不约束未来）是语义判断，属于总结 agent 的职责；
"闸二"（归属层）是出处元数据，由写入方（Wikipedia）按 layer_for 记录，不经过 LLM。

总结 agent 顺带做三件和既有设定有关的标注——都是抛给人的观测，不自动改写设定库：
矛盾（§9.3 冲突告警）、终止（区间失效）、引用（死设定检测的计数来源，§9.5）。
设定以编号列表给它，它只回编号，由调用方映射回 id。
"""

from typing import Protocol

from pydantic import BaseModel, Field
from pydantic_ai import Agent

from fireside_rehearsal.act import Attainment


class CandidateOut(BaseModel):
    statement: str = Field(description="一条会约束未来的新设定")
    contradicts: int = Field(default=0, description="与之矛盾的既有设定编号；不矛盾填 0")


class TerminationOut(BaseModel):
    fact: int = Field(description="本幕之后不再成立的既有设定编号")
    reason: str = Field(default="", description="是本幕里发生的哪件事让它失效的")


class SummaryOutput(BaseModel):
    """总结三项 + 三类标注。deviations 是碰撞价值所在，是重点而非附注。"""

    attainment: Attainment = Field(description="方向里的目标：达成 / 部分 / 未达成")
    deviations: list[str] = Field(description="偏离项：达成但用了没想到的方式，或冒出了方向外的东西")
    fact_candidates: list[CandidateOut] = Field(description="设定候选：本幕新出现的、会约束未来的事实（闸一）")
    terminations: list[TerminationOut] = Field(default_factory=list, description="本幕让哪些既有设定不再成立")
    referenced_facts: list[int] = Field(
        default_factory=list, description="本幕里被用到、产生了后果或约束了角色行为的既有设定编号"
    )


class SummarizerAgentBuilder(Protocol):
    def __call__(self, model: str | None = None, trpg: bool = False) -> Agent[None, SummaryOutput]: ...
