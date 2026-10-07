"""桌外信号（09-insight.md §4.6）：枚举标签 + 原文引用，不做汇总判断。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from fireside_kernel.ids import EventId

OocTag = Literal["stuck", "bored", "confused", "meta"]
OOC_TAGS: frozenset[str] = frozenset({"stuck", "bored", "confused", "meta"})


@dataclass(frozen=True, kw_only=True)
class OocSignal:
    event_id: EventId
    tag: OocTag
    quote: str
