"""Import all mapped entities to populate the SQLAlchemy metadata."""

from fireside.store.entities.access import InviteEntity, PrincipalEntity, SessionEntity
from fireside.store.entities.agents import AgentTraceEntity
from fireside.store.entities.authoring import AuthoringMessageEntity, AuthoringProposalEntity, AuthoringSessionEntity
from fireside.store.entities.games import (
    GameEntity,
    GameEventEntity,
    GameKnowledgeEntity,
    GameReadingCursorEntity,
    GameStateEntity,
    SeatAgentSessionEntity,
    SeatEntity,
)
from fireside.store.entities.llm import LlmUsageEntity
from fireside.store.entities.media import MediaAssetData, MediaAssetEntity
from fireside.store.entities.modules import ModuleEntity, ModuleVersionEntity
from fireside.store.entities.rules import RuleEntity, RuleSnapshotEntity
from fireside.store.entities.settings import SampleInstallEntity, SettingEntity
from fireside.store.entities.world import DocumentBodyUpdateEntity, EntityEntity, WorldEntity
from fireside.store.orm.base import Base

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
    "GameReadingCursorEntity",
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
