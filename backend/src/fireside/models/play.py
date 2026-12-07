"""Immutable game facts and seat-local runtime data."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, JsonValue

from fireside.models.base import FrozenModel
from fireside.models.ids import (
    EntityId,
    GameEventId,
    GameId,
    KnowledgeId,
    MediaAssetId,
    ModuleId,
    ModuleVersionId,
    PrincipalId,
    RuleSnapshotId,
    SeatId,
)
from fireside.models.media import ImageView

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


class Occupant(FrozenModel):
    kind: OccupantKind = "ai"
    principal_id: PrincipalId | None = None
    display_name: str = ""


class Seat(FrozenModel):
    id: SeatId
    game_id: GameId
    role: SeatRole
    name: str
    aliases: tuple[str, ...] = ()
    entity_id: EntityId | None = None
    summary: str = ""
    body_markdown: str = ""
    note: str = ""
    model_id: str | None = None
    occupant: Occupant = Occupant()
    #: Whether the character is present in the shared scene; the GM always is.
    on_scene: bool = True
    sort_order: int = 0
    created_at: datetime
    updated_at: datetime

    @property
    def is_ai(self) -> bool:
        return self.occupant.kind == "ai"


class PendingRoll(FrozenModel):
    seat_id: SeatId
    formula: str
    reason: str = ""
    comparator: RollComparator = ">="
    target: int | None = None


class Scene(FrozenModel):
    title: str = ""
    time: str = ""
    #: Empty place and image are omitted from `model_dump()` so existing rows stay byte-identical.
    place: EntityId | None = Field(default=None, exclude_if=lambda v: v is None)
    image: MediaAssetId | None = Field(default=None, exclude_if=lambda v: v is None)


class Game(FrozenModel):
    id: GameId
    module_id: ModuleId
    module_version_id: ModuleVersionId
    title: str
    rules: str = ""
    rule_snapshot_id: RuleSnapshotId | None = None
    status: GameStatus = "active"
    pace: GamePace = "free"
    scene: Scene = Scene()
    pending_roll: PendingRoll | None = None
    pending_speakers: tuple[SeatId, ...] = ()
    plan: str = ""
    client_key: str | None = None
    created_at: datetime
    updated_at: datetime


class RollOutcome(FrozenModel):
    formula: str
    value: int
    reason: str = ""
    target: int | None = None
    success: bool | None = None
    secret: bool = False
    actor: str = ""
    dice: tuple[int, ...] = ()
    comparator: RollComparator = ">="


class StateChange(FrozenModel):
    key: str
    value: JsonValue
    previous: JsonValue = None
    seat_id: SeatId | None = None
    seat_name: str = ""


class EventDetail(FrozenModel):
    roll: RollOutcome | None = None
    state: StateChange | None = None
    whisper_seat_id: SeatId | None = None
    knowledge_title: str | None = None
    mechanics: dict[str, JsonValue] = Field(default_factory=dict)
    voice: str = ""
    shared: tuple[SeatId, ...] = ()
    doc: EntityId | None = None
    #: Empty image and scene heading fields are omitted from `model_dump()` so existing rows stay byte-identical.
    image: MediaAssetId | None = Field(default=None, exclude_if=lambda v: v is None)
    scene_title: str | None = Field(default=None, exclude_if=lambda v: v is None)
    scene_time: str | None = Field(default=None, exclude_if=lambda v: v is None)


class EventVisibility(FrozenModel):
    # Events stored while parties could split may still carry a "group" key. Validation ignores it, and the
    # recorded seat_ids keep the audience those events had.
    kind: Literal["scene", "seats", "gm_only", "ooc"]
    seat_ids: tuple[SeatId, ...] = ()

    def visible_to(self, viewer: SeatId | None) -> bool:
        """The recipient snapshot preserves information boundaries across scene changes."""
        return viewer is None or self.kind == "ooc" or viewer in self.seat_ids


class GameEvent(FrozenModel):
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


class KnowledgeEntry(FrozenModel):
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


class StateItem(FrozenModel):
    game_id: GameId
    seat_id: SeatId | None
    key: str
    value: JsonValue
    updated_at: datetime


class SeatAgentSession(FrozenModel):
    seat_id: SeatId
    model_id: str
    last_synced_seq: int
    messages_json: str


class GameReadingCursor(FrozenModel):
    """Durable story progress for one authenticated viewer."""

    game_id: GameId
    principal_id: PrincipalId
    last_read_seq: int = Field(default=0, ge=0)
    updated_at: datetime


class ReadingProgress(FrozenModel):
    last_read_seq: int = Field(ge=0)
    unread_count: int = Field(ge=0)


class SeatPlan(FrozenModel):
    entity_id: EntityId | None = None
    role: SeatRole | None = None
    occupant: Occupant = Field(default_factory=Occupant)
    model_id: str | None = None


StepKind = Literal["none", "roll", "gm", "seat"]


class Step(FrozenModel):
    kind: StepKind = "none"
    seat_id: SeatId | None = None


class GameSummary(FrozenModel):
    id: GameId
    module_id: ModuleId
    title: str
    status: GameStatus
    seats: int
    events: int
    gm_kind: OccupantKind
    created_at: datetime
    updated_at: datetime


class GamePage(FrozenModel):
    items: tuple[GameSummary, ...]
    next_cursor: str | None


class SeatPublic(FrozenModel):
    """Identity and controller of a visible seat."""

    id: SeatId
    role: SeatRole
    name: str
    entity_id: EntityId | None
    occupant_kind: OccupantKind
    occupant_name: str
    waiting_for_player: bool
    on_scene: bool
    model_id: str | None


class SeatDetail(FrozenModel):
    """Character details available to the controller and GM."""

    seat_id: SeatId
    name: str
    role: SeatRole
    entity_id: EntityId | None
    summary: str
    body_markdown: str
    note: str
    state: tuple[StateItem, ...]
    images: dict[MediaAssetId, ImageView] = Field(default_factory=dict)


class WhisperThread(FrozenModel):
    seat_id: SeatId
    messages: tuple[GameEvent, ...]
    awaiting_gm: bool


class GmDesk(FrozenModel):
    """The GM desk shared by human and AI controllers."""

    seats: tuple[SeatDetail, ...]
    game_state: tuple[StateItem, ...]
    threads: tuple[WhisperThread, ...]
    notes: str = ""
    plan: str = ""


class GameView(FrozenModel):
    id: GameId
    module_id: ModuleId
    module_version_id: ModuleVersionId
    title: str
    rules_name: str
    status: GameStatus
    pace: GamePace
    scene_title: str
    scene_time: str
    scene_place: EntityId | None
    scene_image: MediaAssetId | None = None
    images: dict[EntityId | MediaAssetId, ImageView]
    pending_roll: PendingRoll | None
    pending_speakers: tuple[SeatId, ...]
    seats: tuple[SeatPublic, ...]
    my_seat_id: SeatId | None
    me: SeatDetail | None
    gm: GmDesk | None
    last_seq: int
    last_read_seq: int
    unread_count: int
    has_pending_work: bool
    created_at: datetime
    updated_at: datetime


class EventPage(FrozenModel):
    events: tuple[GameEvent, ...]
    has_more: bool
    last_read_seq: int
    unread_count: int


class RecapClue(FrozenModel):
    """A revealed clue deduplicated across visible reveal events and knowledge entries."""

    key: str
    title: str
    text: str


class RecapLine(FrozenModel):
    """A character's final visible spoken or action line."""

    key: str
    speaker: str
    text: str
    seat_id: SeatId | None = None


class GameRecap(FrozenModel):
    """Viewer-scoped full-history recap for a game."""

    started_at: datetime
    ended_at: datetime
    duration_seconds: int
    scene_count: int
    roll_count: int
    crit_success_count: int
    crit_fail_count: int
    clues: tuple[RecapClue, ...] = ()
    last_lines: tuple[RecapLine, ...] = ()


class KnowledgeBook(FrozenModel):
    seat_id: SeatId
    entries: tuple[KnowledgeEntry, ...]
    images: dict[MediaAssetId, ImageView] = Field(default_factory=dict)


class CalcResult(FrozenModel):
    code: str
    reason: str = ""
    result: JsonValue = None
    error: str = ""


ReplayView = Literal["owner", "public", "seat"]
