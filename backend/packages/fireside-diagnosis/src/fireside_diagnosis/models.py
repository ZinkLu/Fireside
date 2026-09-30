"""诊断的输出。呈现为观测（"第 12 幕差异项 0"），不呈现为判决（PRD §17.1 #7）。"""

from fireside_rehearsal import ActUsage
from fireside_world import Fact
from pydantic import BaseModel, Field


class IdleFact(BaseModel):
    fact: Fact
    born_act_no: int  # 0 = 幕外写下（世界导入 / 驱动席手写）
    last_referenced_act_no: int | None  # None = 从未在任何一幕里产生后果
    idle_acts: int  # 从出生（或上次被引用）到这条线最新一幕，隔了几幕


class OocNote(BaseModel):
    act_no: int
    speaker: str
    content: str


class Reminder(BaseModel):
    """事前关联提醒：「本幕 A 与 B 同场——他们是宿敌（第 7 幕确立）」。"""

    fact: Fact
    characters: list[str]  # 同场、且在这条设定里出现的角色名
    born_act_no: int


class DiagnosisReport(BaseModel):
    tip_act_no: int
    dead_settings: list[IdleFact] = Field(default_factory=list)  # 属于世界、从未产生后果（§9.5）
    dangling: list[IdleFact] = Field(default_factory=list)  # 埋下之后 / 上次被用到之后再没被用到（§9.2）
    ooc_notes: list[OocNote] = Field(default_factory=list)  # 桌外（§9.4）


class DepthDiff(BaseModel):
    """分岔后第 k 幕：两条线各自发生的事里，有多少对不上。"""

    depth: int  # 分岔后的第几幕（1 起）
    act_no_a: int | None
    act_no_b: int | None
    only_a: list[str] = Field(default_factory=list)
    only_b: list[str] = Field(default_factory=list)
    shared: list[str] = Field(default_factory=list)  # 两边说的是同一件事（取 A 的措辞）
    difference: int = 0  # 差异项 = len(only_a) + len(only_b)
    pending: bool = False  # 有一边还没推到这一幕


class FateDiff(BaseModel):
    """命运分岔：某个角色在两条线的终态设定里不同的部分。"""

    character: str
    only_a: list[str] = Field(default_factory=list)
    only_b: list[str] = Field(default_factory=list)


class Comparison(BaseModel):
    branch_a: str
    branch_b: str
    fork_act_no: int  # 在第几幕之后分开（0 = 从头就分开）
    depths: list[DepthDiff] = Field(default_factory=list)
    final_only_a: list[str] = Field(default_factory=list)  # 终态差异：只在 A 线最新一幕成立的设定
    final_only_b: list[str] = Field(default_factory=list)
    fates: list[FateDiff] = Field(default_factory=list)
    usage: ActUsage = Field(default_factory=ActUsage)  # 这次对照花掉的用量（缓存命中则为 0）
