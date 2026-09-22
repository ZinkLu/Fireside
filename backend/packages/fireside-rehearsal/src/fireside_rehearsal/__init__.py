"""推演域：幕 / 驱动席方向 / 角色实例演出 / 总结三项。

需要 LLM 的只有两处：角色演出（actor）、幕总结（summarizer，内含闸一判断）。
只定义输出模型与构造协议，不含 prompt 与实现。
"""

from fireside_rehearsal.act import Act, ActRepository, ActSummary, Attainment
from fireside_rehearsal.actor import ActorAgentBuilder, ActorTurn
from fireside_rehearsal.runner import ActRunner
from fireside_rehearsal.settings import resolve_model
from fireside_rehearsal.summarizer import SummarizerAgentBuilder, SummaryOutput

__all__ = [
    "Act",
    "ActRepository",
    "ActRunner",
    "ActSummary",
    "ActorAgentBuilder",
    "ActorTurn",
    "Attainment",
    "SummarizerAgentBuilder",
    "SummaryOutput",
    "resolve_model",
]
