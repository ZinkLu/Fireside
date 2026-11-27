"""Immutable game facts and seat-local runtime data."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from pydantic import JsonValue

from fireside_models.ids import (
    EntityId,
    GameEventId,
    GameId,
    KnowledgeId,
    ModuleId,
    ModuleVersionId,
    PrincipalId,
    RuleSnapshotId,
    SeatId,
)

SeatRole = Literal["gm", "player", "npc"]
OccupantKind = Literal["ai", "human"]
GameStatus = Literal["active", "ended"]
GamePace = Literal["free", "turns", "paused"]
EventKind = Literal[
    "narration",
    "speech",
    "action",
    "roll",
    "state",
    "scene",
    "whisper",
    "reveal",
    "system",
    "ooc",
    "note",
    "calculation",
]
KnowledgeSource = Literal["self", "revealed"]
RollComparator = Literal[">=", "<=", ">", "<"]


@dataclass(frozen=True, kw_only=True)
class Occupant:
    kind: OccupantKind = "ai"
    principal_id: PrincipalId | None = None
    display_name: str = ""


@dataclass(frozen=True, kw_only=True)
class Seat:
    id: SeatId
    game_id: GameId
    role: SeatRole
    name: str
    aliases: tuple[str, ...] = ()
    entity_id: EntityId | None = None
    avatar_ref: str | None = None
    summary: str = ""
    body_markdown: str = ""
    note: str = ""
    model_id: str | None = None
    goal: str = ""
    occupant: Occupant = Occupant()
    scene_group: str | None = "main"
    sort_order: int = 0
    created_at: datetime
    updated_at: datetime

    @property
    def is_ai(self) -> bool:
        return self.occupant.kind == "ai"


@dataclass(frozen=True, kw_only=True)
class PendingRoll:
    seat_id: SeatId
    formula: str
    reason: str = ""
    comparator: RollComparator = ">="
    target: int | None = None


@dataclass(frozen=True, kw_only=True)
class Scene:
    title: str = ""
    time: str = ""


@dataclass(frozen=True, kw_only=True)
class Game:
    id: GameId
    module_id: ModuleId
    module_version_id: ModuleVersionId
    title: str
    rules: str = ""
    rule_snapshot_id: RuleSnapshotId | None = None
    status: GameStatus = "active"
    pace: GamePace = "free"
    scene_group: str = "main"
    scenes: dict[str, Scene] = field(default_factory=lambda: {"main": Scene()})
    pending_roll: PendingRoll | None = None
    pending_speakers: tuple[SeatId, ...] = ()
    plan: str = ""
    client_key: str | None = None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class RollOutcome:
    formula: str
    value: int
    reason: str = ""
    target: int | None = None
    success: bool | None = None
    secret: bool = False
    actor: str = ""
    dice: tuple[int, ...] = ()
    comparator: RollComparator = ">="


@dataclass(frozen=True, kw_only=True)
class StateChange:
    key: str
    value: JsonValue
    previous: JsonValue = None
    seat_id: SeatId | None = None
    seat_name: str = ""


@dataclass(frozen=True, kw_only=True)
class EventDetail:
    roll: RollOutcome | None = None
    state: StateChange | None = None
    whisper_seat_id: SeatId | None = None
    knowledge_title: str | None = None
    mechanics: dict[str, JsonValue] = field(default_factory=dict)
    voice: str = ""
    shared: tuple[SeatId, ...] = ()


@dataclass(frozen=True, kw_only=True)
class EventVisibility:
    kind: Literal["scene", "seats", "gm_only", "ooc"]
    group: str | None = None
    seat_ids: tuple[SeatId, ...] = ()

    def visible_to(self, viewer: SeatId | None) -> bool:
        """The recipient snapshot preserves information boundaries across scene changes."""
        return viewer is None or self.kind == "ooc" or viewer in self.seat_ids


@dataclass(frozen=True, kw_only=True)
class GameEvent:
    id: GameEventId
    game_id: GameId
    seq: int
    kind: EventKind
    visibility: EventVisibility
    text: str = ""
    author_seat_id: SeatId | None = None
    detail: EventDetail = EventDetail()
    client_key: str | None = None
    created_at: datetime


@dataclass(frozen=True, kw_only=True)
class KnowledgeEntry:
    id: KnowledgeId
    game_id: GameId
    seat_id: SeatId
    title: str
    source: KnowledgeSource
    text: str
    entity_id: EntityId | None = None
    client_key: str | None = None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class StateItem:
    game_id: GameId
    seat_id: SeatId | None
    key: str
    value: JsonValue
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class SeatAgentSession:
    seat_id: SeatId
    model_id: str
    last_synced_seq: int
    messages_json: str


@dataclass(frozen=True, kw_only=True)
class SeatPlan:
    entity_id: EntityId | None = None
    role: SeatRole | None = None
    occupant: Occupant = field(default_factory=Occupant)
    model_id: str | None = None


StepKind = Literal["none", "roll", "gm", "seat"]


@dataclass(frozen=True, kw_only=True)
class Step:
    kind: StepKind = "none"
    seat_id: SeatId | None = None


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


@dataclass(frozen=True, kw_only=True)
class CalcResult:
    code: str
    reason: str = ""
    result: JsonValue = None
    error: str = ""


ReplayView = Literal["owner", "public", "seat"]
