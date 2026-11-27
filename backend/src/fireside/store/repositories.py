"""Repository composition for the active database."""

from __future__ import annotations

import logging
from functools import cached_property
from typing import TYPE_CHECKING

from fireside_kernel.clock import Clock
from fireside_kernel.events import DomainEvent

from fireside.store.orm.session import collect_event, get_clock

if TYPE_CHECKING:
    from fireside.store.repos.access import SqlInviteRepository, SqlPrincipalRepository, SqlSessionRepository
    from fireside.store.repos.agents import SqlAgentTraceRepository
    from fireside.store.repos.authoring import (
        SqlAuthoringMessageRepository,
        SqlAuthoringProposalRepository,
        SqlAuthoringSessionRepository,
    )
    from fireside.store.repos.blob_references import SqlBlobReferenceRepository
    from fireside.store.repos.docs import SqlDocumentBodyRepository
    from fireside.store.repos.games import (
        SqlGameEventRepository,
        SqlGameRepository,
        SqlGameStateRepository,
        SqlKnowledgeRepository,
        SqlSeatAgentSessionRepository,
        SqlSeatRepository,
    )
    from fireside.store.repos.llm import SqlUsageRepository
    from fireside.store.repos.media import SqlMediaAssetRepository
    from fireside.store.repos.modules import SqlModuleRepository, SqlModuleVersionRepository
    from fireside.store.repos.rules import SqlRuleRepository
    from fireside.store.repos.settings import SqlSampleInstallRepository, SqlSettingsRepository
    from fireside.store.repos.world import SqlEntityRepository, SqlWorldRepository

logger = logging.getLogger(__name__)


class SqlRepositories:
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
    def worlds(self) -> SqlWorldRepository:
        from fireside.store.repos.world import SqlWorldRepository

        return SqlWorldRepository()

    @cached_property
    def entities(self) -> SqlEntityRepository:
        from fireside.store.repos.world import SqlEntityRepository

        return SqlEntityRepository()

    @cached_property
    def document_bodies(self) -> SqlDocumentBodyRepository:
        from fireside.store.repos.docs import SqlDocumentBodyRepository

        return SqlDocumentBodyRepository(self.entities)

    # ---- modules
    @cached_property
    def modules(self) -> SqlModuleRepository:
        from fireside.store.repos.modules import SqlModuleRepository

        return SqlModuleRepository()

    @cached_property
    def module_versions(self) -> SqlModuleVersionRepository:
        from fireside.store.repos.modules import SqlModuleVersionRepository

        return SqlModuleVersionRepository()

    # ---- play
    @cached_property
    def games(self) -> SqlGameRepository:
        from fireside.store.repos.games import SqlGameRepository

        return SqlGameRepository()

    @cached_property
    def seats(self) -> SqlSeatRepository:
        from fireside.store.repos.games import SqlSeatRepository

        return SqlSeatRepository()

    @cached_property
    def game_events(self) -> SqlGameEventRepository:
        from fireside.store.repos.games import SqlGameEventRepository

        return SqlGameEventRepository()

    @cached_property
    def game_knowledge(self) -> SqlKnowledgeRepository:
        from fireside.store.repos.games import SqlKnowledgeRepository

        return SqlKnowledgeRepository()

    @cached_property
    def game_state(self) -> SqlGameStateRepository:
        from fireside.store.repos.games import SqlGameStateRepository

        return SqlGameStateRepository()

    @cached_property
    def seat_agent_sessions(self) -> SqlSeatAgentSessionRepository:
        from fireside.store.repos.games import SqlSeatAgentSessionRepository

        return SqlSeatAgentSessionRepository()

    @cached_property
    def rule_snapshots(self) -> SqlRuleRepository:
        from fireside.store.repos.rules import SqlRuleRepository

        return SqlRuleRepository()

    # ---- authoring
    @cached_property
    def authoring_sessions(self) -> SqlAuthoringSessionRepository:
        from fireside.store.repos.authoring import SqlAuthoringSessionRepository

        return SqlAuthoringSessionRepository()

    @cached_property
    def authoring_messages(self) -> SqlAuthoringMessageRepository:
        from fireside.store.repos.authoring import SqlAuthoringMessageRepository

        return SqlAuthoringMessageRepository()

    @cached_property
    def authoring_proposals(self) -> SqlAuthoringProposalRepository:
        from fireside.store.repos.authoring import SqlAuthoringProposalRepository

        return SqlAuthoringProposalRepository()

    # ---- llm
    @cached_property
    def usage(self) -> SqlUsageRepository:
        from fireside.store.repos.llm import SqlUsageRepository

        return SqlUsageRepository()

    # ---- media
    @cached_property
    def media_assets(self) -> SqlMediaAssetRepository:
        from fireside.store.repos.media import SqlMediaAssetRepository

        return SqlMediaAssetRepository()

    @cached_property
    def blob_references(self) -> SqlBlobReferenceRepository:
        from fireside.store.repos.blob_references import SqlBlobReferenceRepository

        return SqlBlobReferenceRepository()

    # ---- access
    @cached_property
    def principals(self) -> SqlPrincipalRepository:
        from fireside.store.repos.access import SqlPrincipalRepository

        return SqlPrincipalRepository()

    @cached_property
    def sessions(self) -> SqlSessionRepository:
        from fireside.store.repos.access import SqlSessionRepository

        return SqlSessionRepository()

    @cached_property
    def invites(self) -> SqlInviteRepository:
        from fireside.store.repos.access import SqlInviteRepository

        return SqlInviteRepository()

    # ---- agents
    @cached_property
    def agent_traces(self) -> SqlAgentTraceRepository:
        from fireside.store.repos.agents import SqlAgentTraceRepository

        return SqlAgentTraceRepository()

    # ---- settings
    @cached_property
    def settings(self) -> SqlSettingsRepository:
        from fireside.store.repos.settings import SqlSettingsRepository

        return SqlSettingsRepository()

    @cached_property
    def sample_installs(self) -> SqlSampleInstallRepository:
        from fireside.store.repos.settings import SqlSampleInstallRepository

        return SqlSampleInstallRepository()


__all__ = ["SqlRepositories"]
