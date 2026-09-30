"""公屏：append-only 的消息流，就是 event log；幕的 commit 是对它的快照（PRD §6.1）。

版本语义（ADR-0001）：消息归属在幕（act_id）上，写入后不可变。
跨幕的阅读顺序 = 版本线的 lineage（幕的祖先链）× 幕内 seq——公屏本身不理解分支。
"""

from enum import StrEnum
from typing import Protocol

from fireside_world import new_id
from pydantic import BaseModel, Field


class MessageKind(StrEnum):
    NARRATION = "narration"  # 旁白
    ACTION = "action"  # 角色的动作与台词
    DIRECTION = "direction"  # 驱动席的方向 / 指令
    DOWNGRADED_SUMMARY = "downgraded_summary"  # 子 channel 关闭时投递的降级摘要（PRD §6.4）
    ADJUDICATION = "adjudication"  # 裁定：过程在裁定子 channel，结果公开在主公屏（TRPG）
    OOC = "ooc"  # 桌外：玩家跳出角色的元层发言，角色层不可见（TRPG，§9.4）


class Message(BaseModel):
    id: str = Field(default_factory=new_id)
    channel_id: str
    act_id: str  # 归属的幕
    seq: int  # 幕内单调递增，跨该幕的全部子 channel 统一编号（幕内串行，ADR-0002）
    kind: MessageKind
    speaker_character_id: str | None = None  # None = 驱动席 / 系统
    content: str


class PublicScreen(Protocol):
    """公屏日志。只追加，不修改；按幕读取，分支的解析交给版本线（timeline 域）。"""

    def append(self, message: Message) -> None: ...

    def list_by_act(self, act_id: str, channel_ids: set[str] | None = None) -> list[Message]:
        """一幕内的消息，按 seq 排序；channel_ids 过滤到给定的 channel 集合（None = 作者视图，全部）。
        整条线的公屏 = lineage 上每幕的拼接。"""
        ...

    def delete_by_act(self, act_id: str, from_seq: int = 0) -> None:
        """弃掉草稿 / 回滚草稿里失败的一段。已定稿的幕不可变，调用方负责保证。"""
        ...
