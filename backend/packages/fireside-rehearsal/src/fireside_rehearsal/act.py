"""幕：推演与提交的基本单元（PRD §8），同时是版本线上的 commit 节点（ADR-0001）。

parent_act_id 把幕连成一棵树（无 merge，所以是树不是 DAG）；
分支（Branch，timeline 域）只是指向某个幕的 ref。定稿（committed）后不可变。
"""

from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel, Field
from fireside_world import Fact, new_id


class Attainment(StrEnum):
    ACHIEVED = "achieved"
    PARTIAL = "partial"
    MISSED = "missed"


class ActSummary(BaseModel):
    """总结三项输出（PRD §8.4）：报告偏离，不复述剧情。deviations 是碰撞价值所在。"""

    attainment: Attainment
    deviations: list[str] = Field(default_factory=list)
    fact_candidates: list[Fact] = Field(default_factory=list)  # 已过闸一，待冲突裁决后写入 Wikipedia


class Act(BaseModel):
    id: str = Field(default_factory=new_id)
    channel_id: str
    parent_act_id: str | None = None  # None = 首幕；同一父幕可有多个子幕（= 分岔点）
    no: int  # 幕号 = 树深度（首幕为 1），展示用；两条分支可各有自己的"第 9 幕"
    direction: str  # 驱动席的方向：意图而非台词，目的地而非路径（PRD §8.2）
    summary: ActSummary | None = None  # 幕结束后填入
    committed: bool = False  # 定稿（timeline 域执行）；定稿后整幕不可变


class ActRepository(Protocol):
    def save_act(self, act: Act) -> None: ...
    def get_act(self, act_id: str) -> Act | None: ...
    def list_acts(self, channel_id: str) -> list[Act]:
        """channel 内全部幕（跨所有分支）。单条线的视图沿 parent 链取（timeline.lineage）。"""
        ...

    def list_children(self, parent_act_id: str | None, channel_id: str) -> list[Act]:
        """同一父幕的子幕（多于一个 = 分岔点；含未定稿草稿）。"""
        ...
