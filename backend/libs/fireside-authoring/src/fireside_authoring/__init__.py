"""世界观创作助手（21-authoring.md）：作者专用，与故事中的角色 Agent 隔离。

创作会话与待审阅提案的领域模型、仓储端口与用例；模型只能提出可审阅的变更，采纳由作者决定。
"""

from fireside_authoring.domain.model import (
    AuthoringMessage,
    AuthoringMode,
    AuthoringOutput,
    AuthoringSession,
    Citation,
    GenerationRequest,
    MessageResult,
    Operation,
    PreparedReply,
    Proposal,
    ProposalStatus,
    SearchCapabilities,
    SessionDetail,
)
from fireside_authoring.domain.ports import (
    AuthoringMessageRepository,
    AuthoringProposalRepository,
    AuthoringRepos,
    AuthoringSessionRepository,
    WebSearch,
)

__all__ = [
    "AuthoringMessage",
    "AuthoringMessageRepository",
    "AuthoringMode",
    "AuthoringOutput",
    "AuthoringProposalRepository",
    "AuthoringRepos",
    "AuthoringSession",
    "AuthoringSessionRepository",
    "Citation",
    "GenerationRequest",
    "MessageResult",
    "Operation",
    "PreparedReply",
    "Proposal",
    "ProposalStatus",
    "SearchCapabilities",
    "SessionDetail",
    "WebSearch",
]
