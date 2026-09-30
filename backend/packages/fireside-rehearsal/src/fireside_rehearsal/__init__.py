"""推演域：幕 / 驱动席方向 / 角色实例演出 / 总结三项。

需要 LLM 的：角色演出（actor）、幕总结（summarizer，内含闸一判断）、
以及驱动席职能的助手（导演 / 旁白 / 裁定，driver.py）。
本模块导出模型与协议；pydantic-ai 实现在 agents.py，推演循环在 service.py。
"""

from fireside_rehearsal.act import (
    Act,
    ActRepository,
    ActSummary,
    ActUsage,
    Attainment,
    Step,
    StepKind,
    TerminationCandidate,
)
from fireside_rehearsal.actor import ActorAgentBuilder, ActorTurn, PlayerTurn
from fireside_rehearsal.runner import ActRunner
from fireside_rehearsal.settings import register_model, resolve_model
from fireside_rehearsal.summarizer import SummarizerAgentBuilder, SummaryOutput

__all__ = [
    "Act",
    "ActRepository",
    "ActRunner",
    "ActSummary",
    "ActUsage",
    "ActorAgentBuilder",
    "ActorTurn",
    "Attainment",
    "PlayerTurn",
    "Step",
    "StepKind",
    "TerminationCandidate",
    "SummarizerAgentBuilder",
    "SummaryOutput",
    "register_model",
    "resolve_model",
]
