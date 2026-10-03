"""rehearsal 的 Agent 端口实现（Service）。import 本包即登记 ``Hosted*Agent``。"""

from fireside_rehearsal.agents.hosted import (
    HostedActorAgent,
    HostedDirectionAssistant,
    HostedDirectorAgent,
    HostedDriverAgent,
    HostedNarratorAgent,
    HostedSummaryAgent,
)

__all__ = [
    "HostedActorAgent",
    "HostedDirectionAssistant",
    "HostedDirectorAgent",
    "HostedDriverAgent",
    "HostedNarratorAgent",
    "HostedSummaryAgent",
]
