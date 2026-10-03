"""fireside-insight：提醒、对照、衰减、悬置、死设定、桌外信号、折叠（design/10-backend/09-insight.md）。
用例是 IoC Service（``CompareService`` / ``DiagnosticsService`` / ``ReminderService`` 等，见 ``application``）。

依赖：kernel、world、channel、timeline（不依赖 llm / rehearsal / curation / store）。守护：INV-8（观测不评判）、INV-7。
"""

from fireside_insight.application import (
    CompareService,
    DeadFactsService,
    DecayEntry,
    Diagnostics,
    DiagnosticsService,
    FoldService,
    InsightCommonService,
    NullModalRewriter,
    NullOocClassifier,
    OpenConflicts,
    ReminderService,
    Thresholds,
)
from fireside_insight.config import InsightConfig
from fireside_insight.domain.compare import (
    BranchHead,
    Comparison,
    DepthCount,
    ExclusiveEvent,
    FactBrief,
    Fate,
    TerminalDiff,
)
from fireside_insight.domain.fold import Conditional, FoldAct, FoldEdge, FoldNode, FoldResult, IncomingCount
from fireside_insight.domain.ooc import OOC_TAGS, OocSignal
from fireside_insight.domain.ports import (
    DerivedCache,
    InsightRepos,
    ModalRewriter,
    OocClassifier,
    OocLabel,
    ReminderRepository,
)
from fireside_insight.domain.references import Suspension
from fireside_insight.domain.reminder import REMINDER_KINDS, Reminder, dedup_key
from fireside_insight.domain.state import fact_key, state_of

__all__ = [
    "OOC_TAGS",
    "REMINDER_KINDS",
    "BranchHead",
    "CompareService",
    "Comparison",
    "Conditional",
    "DeadFactsService",
    "DecayEntry",
    "DepthCount",
    "DerivedCache",
    "Diagnostics",
    "DiagnosticsService",
    "ExclusiveEvent",
    "FactBrief",
    "Fate",
    "FoldAct",
    "FoldEdge",
    "FoldNode",
    "FoldResult",
    "FoldService",
    "IncomingCount",
    "InsightRepos",
    "InsightCommonService",
    "InsightConfig",
    "ModalRewriter",
    "NullModalRewriter",
    "NullOocClassifier",
    "OocClassifier",
    "OocLabel",
    "OocSignal",
    "OpenConflicts",
    "Reminder",
    "ReminderRepository",
    "ReminderService",
    "Suspension",
    "TerminalDiff",
    "Thresholds",
    "dedup_key",
    "fact_key",
    "state_of",
]
