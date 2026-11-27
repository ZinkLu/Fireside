"""Business events published after a transaction commits. Event names are part of the realtime contract."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from fireside_kernel.events import DomainEvent

from fireside_models.ids import EntityId, GameEventId, GameId, MediaAssetId, SeatId, WorldId


@dataclass(frozen=True, kw_only=True)
class GameEventAppended(DomainEvent):
    """A durable game event was appended."""

    name: ClassVar[str] = "game.event"
    game_id: GameId
    game_event_id: GameEventId
    seq: int


@dataclass(frozen=True, kw_only=True)
class GameUpdated(DomainEvent):
    """Game metadata changed."""

    name: ClassVar[str] = "game.updated"
    game_id: GameId


@dataclass(frozen=True, kw_only=True)
class SeatChanged(DomainEvent):
    name: ClassVar[str] = "seat.changed"
    game_id: GameId
    seat_id: SeatId


@dataclass(frozen=True, kw_only=True)
class KnowledgeChanged(DomainEvent):
    """The knowledge visible to a seat changed."""

    name: ClassVar[str] = "knowledge.changed"
    game_id: GameId
    seat_id: SeatId


@dataclass(frozen=True, kw_only=True)
class UsageRecorded(DomainEvent):
    name: ClassVar[str] = "usage.updated"
    cost_usd_micros: int
    world_id: WorldId | None = None
    game_id: GameId | None = None
    job_id: str | None = None


@dataclass(frozen=True, kw_only=True)
class MediaAssetCreated(DomainEvent):
    name: ClassVar[str] = "media.created"
    world_id: WorldId | None
    asset_id: MediaAssetId


@dataclass(frozen=True, kw_only=True)
class MediaAssetUpdated(DomainEvent):
    name: ClassVar[str] = "media.updated"
    world_id: WorldId | None
    asset_id: MediaAssetId


@dataclass(frozen=True, kw_only=True)
class MediaAssetArchived(DomainEvent):
    name: ClassVar[str] = "media.archived"
    world_id: WorldId | None
    asset_id: MediaAssetId


@dataclass(frozen=True, kw_only=True)
class BodyChanged(DomainEvent):
    """A document body received a Loro update."""

    name: ClassVar[str] = "document.body"
    entity_id: EntityId
    update: bytes
