"""幕：推演与提交的基本单元（PRD §8），同时是版本线上的 commit 节点（ADR-0001）。

parent_act_id 把幕连成一棵树（无 merge，所以是树不是 DAG）；
分支（Branch，timeline 域）只是指向某个幕的 ref。定稿（committed）后不可变。

幕内分段（ADR-0002）：一幕由驱动席串行追加的若干段组成——开场段（导演提示 + 旁白 +
公屏轮次）、再推一段公屏、开一段私聊……每段展开成一串步骤（Step）排进 queue，
推演循环逐个执行。轮到人占的席位时停下等人（P3），所以 queue 必须落盘、可恢复。
"""

from enum import StrEnum
from typing import Protocol

from fireside_world import Fact, new_id
from pydantic import BaseModel, Field


class Attainment(StrEnum):
    ACHIEVED = "achieved"
    PARTIAL = "partial"
    MISSED = "missed"


class TerminationCandidate(BaseModel):
    """总结 agent 认为本幕之后不再成立的既有设定（「守卫被杀」→「守卫在门口」失效）。"""

    id: str = Field(default_factory=new_id)
    fact_id: str
    reason: str = ""


class ActSummary(BaseModel):
    """总结三项输出（PRD §8.4）：报告偏离，不复述剧情。deviations 是碰撞价值所在。"""

    attainment: Attainment
    deviations: list[str] = Field(default_factory=list)
    fact_candidates: list[Fact] = Field(default_factory=list)  # 已过闸一，待人裁决后写入 Wikipedia
    conflicts: dict[str, str] = Field(default_factory=dict)  # 候选 id → 与之矛盾的既有设定 id（§9.3 冲突告警）
    termination_candidates: list[TerminationCandidate] = Field(default_factory=list)
    referenced_fact_ids: list[str] = Field(default_factory=list)  # 本幕用到 / 受其约束的设定（死设定诊断，§9.5）
    dismissed_ids: list[str] = Field(default_factory=list)  # 作者选了"不收"的候选 / 终止候选


class ActUsage(BaseModel):
    """一幕的模型用量。成本落在用户自己的 key 上，必须对用户透明（PRD §13.3）。"""

    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


class StepKind(StrEnum):
    DIRECT = "direct"  # 导演职能：给每个角色下私下提示，彼此不可见（编剧模式）
    NARRATE = "narrate"  # 旁白职能：主公屏的环境描述（text 非空 = 驱动席亲笔，不调模型）
    TURN = "turn"  # 某个角色在某个 channel 里的一轮
    ADJUDICATE = "adjudicate"  # 裁定职能：判定一次尝试（TRPG 模式），过程不公开、结果公开
    CLOSE = "close"  # 关闭子 channel，向主公屏投递降级摘要
    SUMMARIZE = "summarize"  # 总结三项（每段结束重做一次，覆盖整幕）


class Step(BaseModel):
    kind: StepKind
    channel_id: str
    character_id: str | None = None
    text: str = ""  # NARRATE：驱动席写好的旁白；ADJUDICATE：要判定的尝试；DIRECT："auto" = 缺的提示由导演 agent 补


class Act(BaseModel):
    id: str = Field(default_factory=new_id)
    channel_id: str
    branch_id: str  # 草稿归属的平行线；同一 tip 上的两条线各有各的草稿。定稿后仅作出处记录
    parent_act_id: str | None = None  # None = 首幕；同一父幕可有多个子幕（= 分岔点）
    no: int  # 幕号 = 树深度（首幕为 1），展示用；两条分支可各有自己的"第 9 幕"
    direction: str  # 驱动席的方向：意图而非台词，目的地而非路径（PRD §8.2）；TRPG 下是障碍
    director_notes: dict[str, str] = Field(default_factory=dict)  # 驱动席亲笔的每角色提示（角色 id → 提示）
    summary: ActSummary | None = None  # 每段结束后重做
    committed: bool = False  # 定稿（timeline 域执行）；定稿后整幕不可变
    usage: ActUsage | None = None  # 本幕全部模型调用的用量合计
    model: str | None = None  # 本幕用的模型；人类回合之后续跑时沿用

    # ---- 推演循环的可恢复状态 ----
    queue: list[Step] = Field(default_factory=list)  # 尚未执行的步骤
    awaiting: Step | None = None  # 停在人占的席位上，等人写这一轮
    next_seq: int = 0  # 幕内下一条消息的编号
    segments: int = 0  # 已完成的段数
    segment_start_seq: int = 0  # 当前段的起点；这一段失败时回滚到这里
    segment_channel_ids: list[str] = Field(default_factory=list)  # 当前段开辟的子 channel，回滚时一并删除

    @property
    def in_progress(self) -> bool:
        return bool(self.queue) or self.awaiting is not None


class ActRepository(Protocol):
    def save_act(self, act: Act) -> None: ...
    def get_act(self, act_id: str) -> Act | None: ...
    def list_acts(self, channel_id: str) -> list[Act]:
        """channel 内全部幕（跨所有分支）。单条线的视图沿 parent 链取（timeline.lineage）。"""
        ...

    def list_children(self, parent_act_id: str | None, channel_id: str) -> list[Act]:
        """同一父幕的子幕（多于一个 = 分岔点；含未定稿草稿）。"""
        ...

    def list_drafts(self, branch_id: str) -> list[Act]:
        """某条平行线上尚未定稿的草稿幕。"""
        ...

    def delete_act(self, act_id: str) -> None: ...
