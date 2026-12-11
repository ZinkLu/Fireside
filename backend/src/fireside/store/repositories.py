"""Repository composition for the active database."""

from __future__ import annotations

import logging
from functools import cached_property
from typing import TYPE_CHECKING

from fireside_kernel.clock import Clock
from fireside_kernel.events import DomainEvent

from fireside.store.orm.session import collect_event, get_clock

if TYPE_CHECKING:
    from fireside.store.repos.access import InviteRepository, PrincipalRepository, SessionRepository
    from fireside.store.repos.agents import AgentTraceRepository
    from fireside.store.repos.authoring import (
        AuthoringMessageRepository,
        AuthoringProposalRepository,
        AuthoringSessionRepository,
    )
    from fireside.store.repos.blob_references import BlobReferenceRepository
    from fireside.store.repos.docs import DocumentBodyRepository
    from fireside.store.repos.document_index import DocumentIndexRepository
    from fireside.store.repos.games import (
        ConversationWindowRepository,
        GameEventRepository,
        GameReadingCursorRepository,
        GameRepository,
        GameStateRepository,
        SeatRepository,
        SeatTurnCursorRepository,
    )
    from fireside.store.repos.llm import UsageRepository
    from fireside.store.repos.media import MediaAssetRepository
    from fireside.store.repos.modules import ModuleRepository, ModuleVersionRepository
    from fireside.store.repos.rules import RuleRepository
    from fireside.store.repos.samples import SampleInstallRepository
    from fireside.store.repos.world import EntityRepository, WorldRepository

logger = logging.getLogger(__name__)


class Repositories:
    """Stateless repository implementations sharing a clock and session context."""

    def __init__(self, clock: Clock | None = None) -> None:
        self._clock = clock

    @property
    def clock(self) -> Clock:
        return self._clock or get_clock()

    def collect(self, event: DomainEvent) -> None:
        collect_event(event)

    # ---- world
    @cached_property
    def worlds(self) -> WorldRepository:
        from fireside.store.repos.world import WorldRepository

        return WorldRepository(self.document_index)

    @cached_property
    def entities(self) -> EntityRepository:
        from fireside.store.repos.world import EntityRepository

        return EntityRepository()

    @cached_property
    def document_bodies(self) -> DocumentBodyRepository:
        from fireside.store.repos.docs import DocumentBodyRepository

        return DocumentBodyRepository(self.entities)

    @cached_property
    def document_index(self) -> DocumentIndexRepository:
        from fireside.store.repos.document_index import DocumentIndexRepository

        return DocumentIndexRepository()

    # ---- modules
    @cached_property
    def modules(self) -> ModuleRepository:
        from fireside.store.repos.modules import ModuleRepository

        return ModuleRepository(self.document_index)

    @cached_property
    def module_versions(self) -> ModuleVersionRepository:
        from fireside.store.repos.modules import ModuleVersionRepository

        return ModuleVersionRepository(self.document_index)

    # ---- play
    @cached_property
    def games(self) -> GameRepository:
        from fireside.store.repos.games import GameRepository

        return GameRepository()

    @cached_property
    def seats(self) -> SeatRepository:
        from fireside.store.repos.games import SeatRepository

        return SeatRepository()

    @cached_property
    def game_events(self) -> GameEventRepository:
        from fireside.store.repos.games import GameEventRepository

        return GameEventRepository()

    @cached_property
    def game_reading_cursors(self) -> GameReadingCursorRepository:
        from fireside.store.repos.games import GameReadingCursorRepository

        return GameReadingCursorRepository()

    @cached_property
    def game_state(self) -> GameStateRepository:
        from fireside.store.repos.games import GameStateRepository

        return GameStateRepository()

    @cached_property
    def seat_turn_cursors(self) -> SeatTurnCursorRepository:
        from fireside.store.repos.games import SeatTurnCursorRepository

        return SeatTurnCursorRepository()

    @cached_property
    def conversation_windows(self) -> ConversationWindowRepository:
        from fireside.store.repos.games import ConversationWindowRepository

        return ConversationWindowRepository()

    @cached_property
    def rule_snapshots(self) -> RuleRepository:
        from fireside.store.repos.rules import RuleRepository

        return RuleRepository()

    # ---- authoring
    @cached_property
    def authoring_sessions(self) -> AuthoringSessionRepository:
        from fireside.store.repos.authoring import AuthoringSessionRepository

        return AuthoringSessionRepository()

    @cached_property
    def authoring_messages(self) -> AuthoringMessageRepository:
        from fireside.store.repos.authoring import AuthoringMessageRepository

        return AuthoringMessageRepository()

    @cached_property
    def authoring_proposals(self) -> AuthoringProposalRepository:
        from fireside.store.repos.authoring import AuthoringProposalRepository

        return AuthoringProposalRepository()

    # ---- llm
    @cached_property
    def usage(self) -> UsageRepository:
        from fireside.store.repos.llm import UsageRepository

        return UsageRepository()

    # ---- media
    @cached_property
    def media_assets(self) -> MediaAssetRepository:
        from fireside.store.repos.media import MediaAssetRepository

        return MediaAssetRepository()

    @cached_property
    def blob_references(self) -> BlobReferenceRepository:
        from fireside.store.repos.blob_references import BlobReferenceRepository

        return BlobReferenceRepository()

    # ---- access
    @cached_property
    def principals(self) -> PrincipalRepository:
        from fireside.store.repos.access import PrincipalRepository

        return PrincipalRepository()

    @cached_property
    def sessions(self) -> SessionRepository:
        from fireside.store.repos.access import SessionRepository

        return SessionRepository()

    @cached_property
    def invites(self) -> InviteRepository:
        from fireside.store.repos.access import InviteRepository

        return InviteRepository()

    # ---- agents
    @cached_property
    def agent_traces(self) -> AgentTraceRepository:
        from fireside.store.repos.agents import AgentTraceRepository

        return AgentTraceRepository()

    # ---- samples
    @cached_property
    def sample_installs(self) -> SampleInstallRepository:
        from fireside.store.repos.samples import SampleInstallRepository

        return SampleInstallRepository()


__all__ = ["Repositories"]
