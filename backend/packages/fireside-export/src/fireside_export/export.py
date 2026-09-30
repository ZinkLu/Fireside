"""导出（PRD §7.4）：导出是查询，不是生成。

模组 = 世界层的全部 fact；剧本 = 世界层 fact + 该条线的 fact 与 event（及其公屏记录）。
这里是可交换层（JSON schema，§7.4.6）；可读层（Markdown / 打印版 HTML）是它的确定性渲染（render.py），
不走 LLM——结构决策从不交给模型，渲染也暂不需要。
"""

from typing import Literal, Protocol

from fireside_channel import Event, MessageKind
from fireside_world import Fact
from pydantic import BaseModel, Field


class CharacterCard(BaseModel):
    """角色卡：无数值的情境模组只需要人物、动机与秘密（§7.4.5）。"""

    name: str
    persona: str


class ModuleExport(BaseModel):
    """模组：世界处于什么状态。不枚举可能性，提供蕴含可能性的事实。

    可见性分层落成排版分层（§7.4.4）：众所周知的设定进正文，仅作者可见的进 GM notes。
    """

    world_id: str
    world_name: str = ""
    description: str = ""
    characters: list[CharacterCard] = Field(default_factory=list)
    facts: list[Fact] = Field(default_factory=list)  # 取出生值：忽略 event 造成的区间终止


SceneKind = Literal["public", "private", "director", "adjudication"]


class ScriptLine(BaseModel):
    kind: MessageKind
    speaker: str | None = None  # 角色名；None = 旁白 / 系统
    content: str


class ScriptScene(BaseModel):
    """一幕里连续落在同一个 channel 的一段。剧本的读者看得见所有场景，包括密谈（§6.5）。"""

    kind: SceneKind
    title: str
    lines: list[ScriptLine] = Field(default_factory=list)


class ScriptAct(BaseModel):
    no: int
    direction: str
    scenes: list[ScriptScene] = Field(default_factory=list)


class DesignerNote(BaseModel):
    """桌外发言：不进剧本正文，作为设计者备注（§7.4.4）。"""

    act_no: int
    speaker: str
    content: str


class ScriptExport(BaseModel):
    """剧本：事实 + 事件序列，按叙述顺序。剧本属于一条线，不属于整个 channel。"""

    branch_id: str
    branch_name: str = ""
    channel_name: str = ""
    world_name: str = ""
    trpg: bool = False
    characters: list[CharacterCard] = Field(default_factory=list)
    facts: list[Fact] = Field(default_factory=list)  # 世界层 + 该分支 lineage 上出生的 channel 层
    events: list[Event] = Field(default_factory=list)  # lineage 上每幕的事件拼接
    acts: list[ScriptAct] = Field(default_factory=list)  # 公屏记录按幕、按场景
    designer_notes: list[DesignerNote] = Field(default_factory=list)


class Exporter(Protocol):
    def export_module(self, world_id: str) -> ModuleExport:
        """= 取所有 fact where 归属层 = 世界。纯查询，可复现、可审计。"""
        ...

    def export_script(self, branch_id: str) -> ScriptExport:
        """沿该分支的 lineage 收集 fact、event 与各幕记录（只含已定稿的幕）。"""
        ...
