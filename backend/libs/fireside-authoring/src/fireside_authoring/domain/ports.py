"""创作会话、消息与待审阅提案的持久化端口，以及联网检索端口（实现都在上层）。

``fireside_store.SqlRepositories`` 结构化地满足 ``AuthoringRepos``；``WebSearch`` 的 HTTP 实现在
``fireside_server``（只有组合层能发网络请求），由组合根绑定。
"""

from typing import Protocol

from fireside_kernel.ids import AuthoringProposalId, AuthoringSessionId, WorldId
from fireside_kernel.repositories import Repositories

from fireside_authoring.domain.model import (
    AuthoringMessage,
    AuthoringSession,
    Citation,
    Proposal,
    ProposalStatus,
    SearchCapabilities,
)


class AuthoringSessionRepository(Protocol):
    async def get(self, session_id: AuthoringSessionId) -> AuthoringSession | None: ...
    async def by_world(self, world_id: WorldId) -> tuple[AuthoringSession, ...]: ...
    async def add(self, session: AuthoringSession) -> None: ...
    async def save(self, session: AuthoringSession) -> None: ...


class AuthoringMessageRepository(Protocol):
    async def by_session(self, session_id: AuthoringSessionId) -> tuple[AuthoringMessage, ...]: ...
    async def add(self, message: AuthoringMessage) -> None: ...


class AuthoringProposalRepository(Protocol):
    async def get(self, proposal_id: AuthoringProposalId) -> Proposal | None: ...
    async def by_session(self, session_id: AuthoringSessionId) -> tuple[Proposal, ...]: ...
    async def by_world(
        self, world_id: WorldId, *, status: ProposalStatus | None = None, limit: int = 100
    ) -> tuple[Proposal, ...]: ...
    async def add(self, proposal: Proposal) -> None: ...
    async def update_pending(self, proposal: Proposal, *, expected_revision: int) -> bool:
        """只在库里的提案仍是 pending 且版本号等于 ``expected_revision`` 时写入；否则返回 False（已被并发改动）。"""
        ...


class WebSearch(Protocol):
    """作者显式请求的联网检索：只发送检索词，返回带真实 URL 的资料；失败或无结果时抛错，不伪造引文。"""

    def capabilities(self) -> SearchCapabilities: ...
    async def search(self, query: str) -> tuple[Citation, ...]: ...


class AuthoringRepos(Repositories, Protocol):
    @property
    def authoring_sessions(self) -> AuthoringSessionRepository: ...
    @property
    def authoring_messages(self) -> AuthoringMessageRepository: ...
    @property
    def authoring_proposals(self) -> AuthoringProposalRepository: ...
