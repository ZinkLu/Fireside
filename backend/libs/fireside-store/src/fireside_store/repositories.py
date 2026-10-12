"""仓储容器（CONVENTIONS §3 / §4）：进程级单例，作为第一个参数传给用例（``repos``）。

仓储无状态（会话在上下文里），所以容器只是"按名字拿到仓储实例"的地方。每个仓储懒构造一次（``cached_property``），
属性名与各领域包 ``domain/ports.py`` 里 Protocol 声明的名字一致——``SqlRepositories`` 结构化地满足它们全部。
新增仓储：在对应 ``repos/<ctx>.py`` 里实现类，再在这里加一个属性。
"""

from __future__ import annotations

import logging
from functools import cached_property
from typing import TYPE_CHECKING

from fireside_kernel.clock import Clock
from fireside_kernel.events import DomainEvent

from fireside_store.orm.session import collect_event, get_clock

if TYPE_CHECKING:
    from fireside_store.repos.access import SqlInviteRepository, SqlPrincipalRepository, SqlSessionRepository
    from fireside_store.repos.agents import SqlAgentProfileRepository, SqlAgentTraceRepository
    from fireside_store.repos.authoring import (
        SqlAuthoringMessageRepository,
        SqlAuthoringProposalRepository,
        SqlAuthoringSessionRepository,
    )
    from fireside_store.repos.caches import (
        SqlDerivedCacheRepository,
        SqlDistillCacheRepository,
        SqlMonologueCacheRepository,
    )
    from fireside_store.repos.channel import (
        SqlChannelRepository,
        SqlEventRepository,
        SqlSeatRepository,
        SqlSubChannelRepository,
    )
    from fireside_store.repos.curation import SqlAnnotationRepository, SqlCandidateRepository, SqlConflictRepository
    from fireside_store.repos.export import SqlExportJobRepository
    from fireside_store.repos.import_ import SqlImportRepository
    from fireside_store.repos.insight import SqlReminderRepository
    from fireside_store.repos.llm import SqlEmbeddingCacheRepository, SqlUsageRepository
    from fireside_store.repos.media import (
        SqlGenerationJobRepository,
        SqlMediaAssetRepository,
        SqlMediaBindingRepository,
        SqlStylePresetRepository,
        SqlVoiceLineRepository,
        SqlVoiceProfileRepository,
    )
    from fireside_store.repos.memory import SqlFactRetrievalIndex
    from fireside_store.repos.publication import SqlWorkRepository, SqlWorkVersionRepository
    from fireside_store.repos.rehearsal import SqlActRecordRepository, SqlAdvanceTaskRepository, SqlRunRepository
    from fireside_store.repos.settings import SqlSampleInstallRepository, SqlSettingsRepository
    from fireside_store.repos.theme import SqlStoryThemeRepository, SqlThemeTemplateRepository
    from fireside_store.repos.timeline import SqlActRepository, SqlBranchRepository, SqlTimelineRepository
    from fireside_store.repos.world import (
        SqlEntityRepository,
        SqlFactReferenceRepository,
        SqlFactRepository,
        SqlTerminationRepository,
        SqlWorldRepository,
    )

logger = logging.getLogger(__name__)


class SqlRepositories:
    """全部仓储 + ``clock`` + ``collect``。"""

    def __init__(self, clock: Clock | None = None) -> None:
        self._clock = clock

    @cached_property
    def works(self) -> SqlWorkRepository:
        from fireside_store.repos.publication import SqlWorkRepository

        return SqlWorkRepository()

    @cached_property
    def work_versions(self) -> SqlWorkVersionRepository:
        from fireside_store.repos.publication import SqlWorkVersionRepository

        return SqlWorkVersionRepository()

    @property
    def clock(self) -> Clock:
        return self._clock or get_clock()

    def collect(self, event: DomainEvent) -> None:
        collect_event(event)

    # ---- world
    @cached_property
    def worlds(self) -> SqlWorldRepository:
        from fireside_store.repos.world import SqlWorldRepository

        return SqlWorldRepository()

    @cached_property
    def entities(self) -> SqlEntityRepository:
        from fireside_store.repos.world import SqlEntityRepository

        return SqlEntityRepository()

    @cached_property
    def facts(self) -> SqlFactRepository:
        from fireside_store.repos.world import SqlFactRepository

        return SqlFactRepository()

    @cached_property
    def terminations(self) -> SqlTerminationRepository:
        from fireside_store.repos.world import SqlTerminationRepository

        return SqlTerminationRepository()

    @cached_property
    def fact_refs(self) -> SqlFactReferenceRepository:
        from fireside_store.repos.world import SqlFactReferenceRepository

        return SqlFactReferenceRepository()

    # ---- theme
    @cached_property
    def theme_templates(self) -> SqlThemeTemplateRepository:
        from fireside_store.repos.theme import SqlThemeTemplateRepository

        return SqlThemeTemplateRepository()

    @cached_property
    def story_themes(self) -> SqlStoryThemeRepository:
        from fireside_store.repos.theme import SqlStoryThemeRepository

        return SqlStoryThemeRepository()

    # ---- authoring
    @cached_property
    def authoring_sessions(self) -> SqlAuthoringSessionRepository:
        from fireside_store.repos.authoring import SqlAuthoringSessionRepository

        return SqlAuthoringSessionRepository()

    @cached_property
    def authoring_messages(self) -> SqlAuthoringMessageRepository:
        from fireside_store.repos.authoring import SqlAuthoringMessageRepository

        return SqlAuthoringMessageRepository()

    @cached_property
    def authoring_proposals(self) -> SqlAuthoringProposalRepository:
        from fireside_store.repos.authoring import SqlAuthoringProposalRepository

        return SqlAuthoringProposalRepository()

    # ---- timeline
    @cached_property
    def timelines(self) -> SqlTimelineRepository:
        from fireside_store.repos.timeline import SqlTimelineRepository

        return SqlTimelineRepository()

    @cached_property
    def acts(self) -> SqlActRepository:
        from fireside_store.repos.timeline import SqlActRepository

        return SqlActRepository()

    @cached_property
    def branches(self) -> SqlBranchRepository:
        from fireside_store.repos.timeline import SqlBranchRepository

        return SqlBranchRepository()

    # ---- channel
    @cached_property
    def channels(self) -> SqlChannelRepository:
        from fireside_store.repos.channel import SqlChannelRepository

        return SqlChannelRepository()

    @cached_property
    def seats(self) -> SqlSeatRepository:
        from fireside_store.repos.channel import SqlSeatRepository

        return SqlSeatRepository()

    @cached_property
    def sub_channels(self) -> SqlSubChannelRepository:
        from fireside_store.repos.channel import SqlSubChannelRepository

        return SqlSubChannelRepository()

    @cached_property
    def events(self) -> SqlEventRepository:
        from fireside_store.repos.channel import SqlEventRepository

        return SqlEventRepository()

    # ---- rehearsal
    @cached_property
    def act_records(self) -> SqlActRecordRepository:
        from fireside_store.repos.rehearsal import SqlActRecordRepository

        return SqlActRecordRepository()

    @cached_property
    def runs(self) -> SqlRunRepository:
        from fireside_store.repos.rehearsal import SqlRunRepository

        return SqlRunRepository()

    @cached_property
    def advance_tasks(self) -> SqlAdvanceTaskRepository:
        from fireside_store.repos.rehearsal import SqlAdvanceTaskRepository

        return SqlAdvanceTaskRepository()

    # ---- curation
    @cached_property
    def candidates(self) -> SqlCandidateRepository:
        from fireside_store.repos.curation import SqlCandidateRepository

        return SqlCandidateRepository()

    @cached_property
    def conflicts(self) -> SqlConflictRepository:
        from fireside_store.repos.curation import SqlConflictRepository

        return SqlConflictRepository()

    @cached_property
    def annotations(self) -> SqlAnnotationRepository:
        from fireside_store.repos.curation import SqlAnnotationRepository

        return SqlAnnotationRepository()

    # ---- insight
    @cached_property
    def reminders(self) -> SqlReminderRepository:
        from fireside_store.repos.insight import SqlReminderRepository

        return SqlReminderRepository()

    # ---- llm
    @cached_property
    def usage(self) -> SqlUsageRepository:
        from fireside_store.repos.llm import SqlUsageRepository

        return SqlUsageRepository()

    @cached_property
    def embedding_cache(self) -> SqlEmbeddingCacheRepository:
        from fireside_store.repos.llm import SqlEmbeddingCacheRepository

        return SqlEmbeddingCacheRepository()

    # ---- caches
    @cached_property
    def distill_cache(self) -> SqlDistillCacheRepository:
        from fireside_store.repos.caches import SqlDistillCacheRepository

        return SqlDistillCacheRepository()

    @cached_property
    def monologue_cache(self) -> SqlMonologueCacheRepository:
        from fireside_store.repos.caches import SqlMonologueCacheRepository

        return SqlMonologueCacheRepository()

    @cached_property
    def derived_cache(self) -> SqlDerivedCacheRepository:
        from fireside_store.repos.caches import SqlDerivedCacheRepository

        return SqlDerivedCacheRepository()

    @cached_property
    def memory_index(self) -> SqlFactRetrievalIndex:
        from fireside_store.repos.memory import SqlFactRetrievalIndex

        return SqlFactRetrievalIndex()

    # ---- export
    @cached_property
    def exports(self) -> SqlExportJobRepository:
        from fireside_store.repos.export import SqlExportJobRepository

        return SqlExportJobRepository()

    # ---- import_
    @cached_property
    def imports(self) -> SqlImportRepository:
        from fireside_store.repos.import_ import SqlImportRepository

        return SqlImportRepository()

    # ---- media
    @cached_property
    def media_assets(self) -> SqlMediaAssetRepository:
        from fireside_store.repos.media import SqlMediaAssetRepository

        return SqlMediaAssetRepository()

    @cached_property
    def media_bindings(self) -> SqlMediaBindingRepository:
        from fireside_store.repos.media import SqlMediaBindingRepository

        return SqlMediaBindingRepository()

    @cached_property
    def style_presets(self) -> SqlStylePresetRepository:
        from fireside_store.repos.media import SqlStylePresetRepository

        return SqlStylePresetRepository()

    @cached_property
    def generations(self) -> SqlGenerationJobRepository:
        from fireside_store.repos.media import SqlGenerationJobRepository

        return SqlGenerationJobRepository()

    @cached_property
    def voice_profiles(self) -> SqlVoiceProfileRepository:
        from fireside_store.repos.media import SqlVoiceProfileRepository

        return SqlVoiceProfileRepository()

    @cached_property
    def voice_lines(self) -> SqlVoiceLineRepository:
        from fireside_store.repos.media import SqlVoiceLineRepository

        return SqlVoiceLineRepository()

    # ---- access
    @cached_property
    def principals(self) -> SqlPrincipalRepository:
        from fireside_store.repos.access import SqlPrincipalRepository

        return SqlPrincipalRepository()

    @cached_property
    def sessions(self) -> SqlSessionRepository:
        from fireside_store.repos.access import SqlSessionRepository

        return SqlSessionRepository()

    @cached_property
    def invites(self) -> SqlInviteRepository:
        from fireside_store.repos.access import SqlInviteRepository

        return SqlInviteRepository()

    # ---- agents
    @cached_property
    def agent_profiles(self) -> SqlAgentProfileRepository:
        from fireside_store.repos.agents import SqlAgentProfileRepository

        return SqlAgentProfileRepository()

    @cached_property
    def agent_traces(self) -> SqlAgentTraceRepository:
        from fireside_store.repos.agents import SqlAgentTraceRepository

        return SqlAgentTraceRepository()

    # ---- settings
    @cached_property
    def settings(self) -> SqlSettingsRepository:
        from fireside_store.repos.settings import SqlSettingsRepository

        return SqlSettingsRepository()

    @cached_property
    def sample_installs(self) -> SqlSampleInstallRepository:
        from fireside_store.repos.settings import SqlSampleInstallRepository

        return SqlSampleInstallRepository()


__all__ = ["SqlRepositories"]
