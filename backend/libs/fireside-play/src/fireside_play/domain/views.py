"""Table views assembled for the observing owner, GM or one character seat."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from fireside_kernel.ids import EntityId, GameId, ModuleId, ModuleVersionId, SeatId

from fireside_play.domain.model import (
    GameEvent,
    GamePace,
    GameStatus,
    KnowledgeEntry,
    OccupantKind,
    PendingRoll,
    SeatRole,
    StateItem,
)


@dataclass(frozen=True, kw_only=True)
class GameSummary:
    id: GameId
    module_id: ModuleId
    title: str
    status: GameStatus
    seats: int
    events: int
    gm_kind: OccupantKind
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class GamePage:
    items: tuple[GameSummary, ...]
    next_cursor: str | None


@dataclass(frozen=True, kw_only=True)
class SeatPublic:
    """Identity and controller of a visible seat."""

    id: SeatId
    role: SeatRole
    name: str
    avatar_ref: str | None
    occupant_kind: OccupantKind
    occupant_name: str
    waiting_for_player: bool
    scene_group: str | None
    model_id: str | None


@dataclass(frozen=True, kw_only=True)
class SeatDetail:
    """Character details available to the controller and GM."""

    seat_id: SeatId
    name: str
    role: SeatRole
    entity_id: EntityId | None
    summary: str
    body_markdown: str
    note: str
    goal: str
    state: tuple[StateItem, ...]


@dataclass(frozen=True, kw_only=True)
class WhisperThread:
    seat_id: SeatId
    messages: tuple[GameEvent, ...]
    awaiting_gm: bool


@dataclass(frozen=True, kw_only=True)
class GmDesk:
    """The GM desk shared by human and AI controllers."""

    seats: tuple[SeatDetail, ...]
    game_state: tuple[StateItem, ...]
    threads: tuple[WhisperThread, ...]
    notes: str = ""
    plan: str = ""


@dataclass(frozen=True, kw_only=True)
class GameView:
    id: GameId
    module_id: ModuleId
    module_version_id: ModuleVersionId
    title: str
    rules_name: str
    status: GameStatus
    pace: GamePace
    scene_group: str | None
    scene_title: str
    scene_time: str
    pending_roll: PendingRoll | None
    pending_speakers: tuple[SeatId, ...]
    seats: tuple[SeatPublic, ...]
    my_seat_id: SeatId | None
    me: SeatDetail | None
    gm: GmDesk | None
    last_seq: int
    has_pending_work: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class EventPage:
    events: tuple[GameEvent, ...]
    has_more: bool


@dataclass(frozen=True, kw_only=True)
class KnowledgeBook:
    seat_id: SeatId
    entries: tuple[KnowledgeEntry, ...]


__all__ = [
    "EventPage",
    "GamePage",
    "GameSummary",
    "GameView",
    "GmDesk",
    "KnowledgeBook",
    "SeatDetail",
    "SeatPublic",
    "WhisperThread",
]
