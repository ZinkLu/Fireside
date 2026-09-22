"""公屏：append-only 的消息流，就是 event log；幕的 commit 是对它的快照（PRD §6.1）。

版本语义（ADR-0001）：消息归属在幕（act_id）上，写入后不可变。
跨幕的阅读顺序 = 版本线的 lineage（幕的祖先链）× 幕内 seq——公屏本身不理解分支。
"""

from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel, Field
from fireside_world import new_id


class MessageKind(StrEnum):
    NARRATION = "narration"  # 旁白
    ACTION = "action"  # 角色的动作与台词
    DIRECTION = "direction"  # 驱动席的方向 / 指令
    DOWNGRADED_SUMMARY = "downgraded_summary"  # 子 channel 关闭时投递的降级摘要（PRD §6.4）


class Message(BaseModel):
    id: str = Field(default_factory=new_id)
    channel_id: str
    act_id: str  # 归属的幕
    seq: int  # 幕内单调递增
    kind: MessageKind
    speaker_character_id: str | None = None  # None = 驱动席 / 系统
    content: str


class PublicScreen(Protocol):
    """公屏日志。只追加，不修改；按幕读取，分支的解析交给版本线（timeline 域）。"""

    def append(self, message: Message) -> None: ...

    def list_by_act(self, channel_id: str, act_id: str) -> list[Message]:
        """一幕内的消息，按 seq 排序。整条线的公屏 = lineage 上每幕的拼接。"""
        ...
