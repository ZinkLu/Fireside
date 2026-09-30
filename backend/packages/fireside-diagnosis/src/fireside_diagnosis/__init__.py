"""诊断域（PRD §9）：五项指标全是结构查询或计数，没有一项是打分（P1）。

- 死设定 / 伏笔悬置（§9.5 / §9.2）：设定上次被引用是第几幕。零 LLM——引用关系由每幕总结顺带标出。
- 事前关联提醒（§9.3）：同场的角色之间已有什么设定。零 LLM。
- 桌外记录（§9.4）：玩家 Agent 跳出角色说的话，直接就是 bug 报告。零 LLM。
- 对照 / 分歧衰减（§8.5 / §9.1）：分岔之后每一幕两条线各自发生了什么、哪些其实是同一件事。
  "是不是同一件事"是唯一需要模型的判断（待决 #2 的 MVP 解法），结果按内容哈希缓存；幕不可变，缓存永不失效。
"""

from fireside_diagnosis.models import (
    Comparison,
    DepthDiff,
    DiagnosisReport,
    FateDiff,
    IdleFact,
    OocNote,
    Reminder,
)
from fireside_diagnosis.service import Diagnostician

__all__ = [
    "Comparison",
    "DepthDiff",
    "DiagnosisReport",
    "Diagnostician",
    "FateDiff",
    "IdleFact",
    "OocNote",
    "Reminder",
]
