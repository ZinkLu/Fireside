"""Import all mapped entities to populate the SQLAlchemy metadata."""

from fireside_store.entities.access import InviteEntity, PrincipalEntity, SessionEntity
from fireside_store.entities.agents import AgentTraceEntity
from fireside_store.entities.authoring import AuthoringMessageEntity, AuthoringProposalEntity, AuthoringSessionEntity
from fireside_store.entities.games import (
    GameEntity,
    GameEventEntity,
    GameKnowledgeEntity,
    GameStateEntity,
    SeatAgentSessionEntity,
    SeatEntity,
)
from fireside_store.entities.llm import LlmUsageEntity
from fireside_store.entities.media import MediaAssetData, MediaAssetEntity
from fireside_store.entities.modules import ModuleEntity, ModuleVersionEntity
from fireside_store.entities.rules import RuleEntity, RuleSnapshotEntity
from fireside_store.entities.settings import SampleInstallEntity, SettingEntity
from fireside_store.entities.world import DocumentBodyUpdateEntity, EntityEntity, WorldEntity
from fireside_store.orm.base import Base

__all__ = [
    "AgentTraceEntity",
    "AuthoringMessageEntity",
    "AuthoringProposalEntity",
    "AuthoringSessionEntity",
    "Base",
    "DocumentBodyUpdateEntity",
    "EntityEntity",
    "GameEntity",
    "GameEventEntity",
    "GameKnowledgeEntity",
    "GameStateEntity",
    "InviteEntity",
    "LlmUsageEntity",
    "MediaAssetData",
    "MediaAssetEntity",
    "ModuleEntity",
    "ModuleVersionEntity",
    "PrincipalEntity",
    "RuleEntity",
    "RuleSnapshotEntity",
    "SampleInstallEntity",
    "SeatEntity",
    "SeatAgentSessionEntity",
    "SessionEntity",
    "SettingEntity",
    "WorldEntity",
]
