"""insight 的用例（Service）。import 本包即在 IoC 登记表里登记全部 Service（组合根靠它解析字符串注解）。"""

from fireside_insight.application.common import InsightCommonService, Thresholds, WorldFacts
from fireside_insight.application.compare import CompareService
from fireside_insight.application.dead_facts import DeadFactsService
from fireside_insight.application.diagnostics import DecayEntry, Diagnostics, DiagnosticsService, OpenConflicts
from fireside_insight.application.fold import FoldService
from fireside_insight.application.null_adapters import NullModalRewriter, NullOocClassifier
from fireside_insight.application.reminders import ReminderService

__all__ = [
    "CompareService",
    "DeadFactsService",
    "DecayEntry",
    "Diagnostics",
    "DiagnosticsService",
    "FoldService",
    "InsightCommonService",
    "NullModalRewriter",
    "NullOocClassifier",
    "OpenConflicts",
    "ReminderService",
    "Thresholds",
    "WorldFacts",
]
