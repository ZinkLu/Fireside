"""Authoring persistence and search ports."""

from typing import Protocol

from fireside_kernel.ids import AuthoringProposalId, AuthoringSessionId, ModuleId, WorldId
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
    async def by_module(self, module_id: ModuleId) -> tuple[AuthoringSession, ...]: ...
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
    async def read_history(
        self, world_id: WorldId, module_id: ModuleId | None, session_id: AuthoringSessionId | None
    ) -> tuple[tuple[Proposal, ...], frozenset[AuthoringProposalId]]:
        """Capture mutable and recent proposals, plus the IDs of older immutable proposals in scope."""
        ...

    async def add(self, proposal: Proposal) -> None: ...
    async def update_pending(self, proposal: Proposal, *, expected_revision: int) -> bool:
        """Update only a pending proposal at the expected revision."""
        ...


class WebSearch(Protocol):
    """Explicit external search query supplied by the author."""

    def capabilities(self) -> SearchCapabilities: ...
    async def search(self, query: str) -> tuple[Citation, ...]: ...


class AuthoringRepos(Repositories, Protocol):
    @property
    def authoring_sessions(self) -> AuthoringSessionRepository: ...
    @property
    def authoring_messages(self) -> AuthoringMessageRepository: ...
    @property
    def authoring_proposals(self) -> AuthoringProposalRepository: ...
