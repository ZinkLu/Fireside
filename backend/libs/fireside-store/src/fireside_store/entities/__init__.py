"""ORM 实体：按上下文分模块，与迁移后的最终 schema 一一对应；导入本包即得到完整的 ``Base.metadata``。"""

from fireside_store.entities.access import InviteEntity, PrincipalEntity, SessionEntity
from fireside_store.entities.agents import AgentProfileEntity, AgentTraceEntity
from fireside_store.entities.authoring import AuthoringMessageEntity, AuthoringProposalEntity, AuthoringSessionEntity
from fireside_store.entities.caches import DerivedCacheEntity, DistillCacheEntity, MonologueCacheEntity
from fireside_store.entities.channel import (
    ChannelEntity,
    EventAudienceEntity,
    EventEntity,
    SeatEntity,
    SubChannelEntity,
    SubChannelMemberEntity,
)
from fireside_store.entities.curation import AnnotationEntity, ConflictEntity, FactCandidateEntity
from fireside_store.entities.insight import ReminderData, ReminderEntity
from fireside_store.entities.llm import EmbeddingCacheEntity, LlmUsageEntity
from fireside_store.entities.media import (
    MediaAssetData,
    MediaAssetEntity,
    MediaBindingEntity,
    MediaBindingKnowledgeEntity,
    MediaGenerationEntity,
    MediaStylePresetEntity,
    MediaVoiceLineEntity,
    MediaVoiceProfileEntity,
)
from fireside_store.entities.publication import WorkEntity, WorkVersionEntity
from fireside_store.entities.rehearsal import ActRecordEntity, AdvanceTaskEntity, RunEntity
from fireside_store.entities.settings import SampleInstallEntity, SettingEntity
from fireside_store.entities.theme import StoryThemeEntity, ThemeTemplateEntity
from fireside_store.entities.timeline import ActEntity, BranchEntity, TimelineEntity
from fireside_store.entities.transfer import ExportEntity, ImportChunkEntity, ImportEntity, ImportItemEntity
from fireside_store.entities.world import (
    CharacterProfileEntity,
    EntityEntity,
    FactEntity,
    FactKnowledgeEntity,
    FactReferenceEntity,
    FactTerminationEntity,
    PurgeWorldEntity,
    WorldEntity,
)
from fireside_store.orm.base import Base

__all__ = [
    "AuthoringMessageEntity",
    "AuthoringProposalEntity",
    "AuthoringSessionEntity",
    "ActEntity",
    "ActRecordEntity",
    "AdvanceTaskEntity",
    "AgentProfileEntity",
    "AgentTraceEntity",
    "AnnotationEntity",
    "Base",
    "BranchEntity",
    "ChannelEntity",
    "CharacterProfileEntity",
    "ConflictEntity",
    "DerivedCacheEntity",
    "DistillCacheEntity",
    "EmbeddingCacheEntity",
    "EntityEntity",
    "EventAudienceEntity",
    "EventEntity",
    "ExportEntity",
    "FactCandidateEntity",
    "FactEntity",
    "FactKnowledgeEntity",
    "FactReferenceEntity",
    "FactTerminationEntity",
    "ImportChunkEntity",
    "ImportEntity",
    "ImportItemEntity",
    "InviteEntity",
    "LlmUsageEntity",
    "MediaAssetData",
    "MediaAssetEntity",
    "MediaBindingEntity",
    "MediaBindingKnowledgeEntity",
    "MediaGenerationEntity",
    "MediaStylePresetEntity",
    "MediaVoiceLineEntity",
    "MediaVoiceProfileEntity",
    "MonologueCacheEntity",
    "PrincipalEntity",
    "PurgeWorldEntity",
    "ReminderData",
    "ReminderEntity",
    "RunEntity",
    "SampleInstallEntity",
    "SeatEntity",
    "SessionEntity",
    "SettingEntity",
    "SubChannelEntity",
    "SubChannelMemberEntity",
    "StoryThemeEntity",
    "ThemeTemplateEntity",
    "TimelineEntity",
    "WorldEntity",
    "WorkEntity",
    "WorkVersionEntity",
]
