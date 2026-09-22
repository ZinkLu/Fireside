"""Event：发生在某一幕的事，资产模型两大类之二（PRD §7）。

天然多条，属于本次演出（channel 层）。剧本 = fact + event 序列。
归属在幕（act_id）上，写入后不可变；分支相关性由此而来（ADR-0001）。
"""

from typing import Protocol

from pydantic import BaseModel, Field
from fireside_world import new_id


class Event(BaseModel):
    id: str = Field(default_factory=new_id)
    description: str
    channel_id: str
    act_id: str  # 归属的幕
    character_id: str | None = None  # 主要行动者，可为空（如旁白事件）


class EventLog(Protocol):
    def append(self, event: Event) -> None: ...

    def list_by_act(self, channel_id: str, act_id: str) -> list[Event]:
        """一幕内的事件。整条线的事件序列 = lineage 上每幕的拼接。"""
        ...
