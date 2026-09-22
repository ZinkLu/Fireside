"""导出（PRD §7.4）：导出是查询，不是生成。

模组 = 世界层的全部 fact；剧本 = 世界层 fact + 该 channel 的 fact 与 event。
LLM 只在渲染（结构 → 散文）介入，不介入"该导什么"；渲染协议后续单独定义
（可读层 PDF / Markdown 是可交换层的渲染，见 §7.4.6 三层承载格式）。
"""

from typing import Protocol

from pydantic import BaseModel, Field
from fireside_channel import Event
from fireside_world import Fact


class ModuleExport(BaseModel):
    """模组：世界处于什么状态。不枚举可能性，提供蕴含可能性的事实。"""

    world_id: str
    facts: list[Fact] = Field(default_factory=list)  # 取出生值：忽略 event 造成的区间终止


class ScriptExport(BaseModel):
    """剧本：事实 + 事件序列，按叙述顺序。剧本属于一条线，不属于整个 channel。"""

    branch_id: str
    facts: list[Fact] = Field(default_factory=list)  # 世界层 + 该分支 lineage 上出生的 channel 层
    events: list[Event] = Field(default_factory=list)  # lineage 上每幕的事件拼接


class Exporter(Protocol):
    def export_module(self, world_id: str) -> ModuleExport:
        """= 取所有 fact where 归属层 = 世界。纯查询，可复现、可审计。"""
        ...

    def export_script(self, branch_id: str) -> ScriptExport:
        """沿该分支（默认正传）的 lineage 收集 fact 与 event。"""
        ...
