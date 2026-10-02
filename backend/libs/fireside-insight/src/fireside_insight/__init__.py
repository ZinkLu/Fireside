"""fireside-insight：提醒、对照、衰减、悬置、死设定、桌外信号、折叠（design/10-backend/09-insight.md）。
全部用例 ``async``，第一个参数 ``repos``（``InsightRepos``）。

依赖：kernel、world、channel、timeline（不依赖 llm / rehearsal / curation / store）。守护：INV-8（观测不评判）、INV-7。
"""

from fireside_insight.application.compare import compare
from fireside_insight.application.dead_facts import dead_facts
from fireside_insight.application.diagnostics import DecayEntry, Diagnostics, OpenConflicts, Thresholds, diagnostics
from fireside_insight.application.fold import fold
from fireside_insight.application.null_adapters import NullModalRewriter, NullOocClassifier
from fireside_insight.application.reminders import (
    dismiss_reminder,
    list_reminders,
    post_act_reminders,
    pre_act_reminders,
    use_reminder,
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
    "Comparison",
    "Conditional",
    "DecayEntry",
    "DepthCount",
    "DerivedCache",
    "Diagnostics",
    "ExclusiveEvent",
    "FactBrief",
    "Fate",
    "FoldAct",
    "FoldEdge",
    "FoldNode",
    "FoldResult",
    "IncomingCount",
    "InsightRepos",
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
    "Suspension",
    "TerminalDiff",
    "Thresholds",
    "compare",
    "dead_facts",
    "dedup_key",
    "diagnostics",
    "dismiss_reminder",
    "fact_key",
    "fold",
    "list_reminders",
    "post_act_reminders",
    "pre_act_reminders",
    "state_of",
    "use_reminder",
]
