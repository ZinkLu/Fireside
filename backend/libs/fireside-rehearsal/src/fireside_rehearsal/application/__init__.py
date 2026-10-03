"""rehearsal 的用例（Service）。import 本包即在 IoC 登记表里登记全部 Service（组合根靠它解析字符串注解）。

Agent 端口的实现（``Hosted*Agent``）在 ``fireside_rehearsal.agents``，import 那个包登记它们。
"""

from fireside_rehearsal.application.acts import ActDetail, ActService, DirectionInput
from fireside_rehearsal.application.advance import AdvanceExecutor, AdvanceService
from fireside_rehearsal.application.cast import RepoCastProvider, RepoEntityProbe
from fireside_rehearsal.application.digest import DigestService
from fireside_rehearsal.application.preconditions import PreconditionService
from fireside_rehearsal.application.preview import RehearsalPreviewService, TurnPreview
from fireside_rehearsal.application.quote import ActQuoteService, AgentModels
from fireside_rehearsal.application.runs import RunCancelledError, RunCoordinator, RunExecutor, RunService
from fireside_rehearsal.application.suggest import SuggestService

__all__ = [
    "ActDetail",
    "ActQuoteService",
    "ActService",
    "AdvanceExecutor",
    "AdvanceService",
    "AgentModels",
    "DigestService",
    "DirectionInput",
    "PreconditionService",
    "RehearsalPreviewService",
    "RepoCastProvider",
    "RepoEntityProbe",
    "RunCancelledError",
    "RunCoordinator",
    "RunExecutor",
    "RunService",
    "SuggestService",
    "TurnPreview",
]
