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
#: A single turn-based floor: `active` lets the queue advance, `paused` is the only brake on AI chains.
GamePace = Literal["active", "paused"]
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
    #: How the modifier was derived; empty values are omitted so stored rows stay byte-identical.
    basis: str = Field(default="", exclude_if=lambda v: not v)


class Scene(FrozenModel):
    title: str = ""
    time: str = ""
    #: Empty place and image are omitted from `model_dump()` so existing rows stay byte-identical.
    place: EntityId | None = Field(default=None, exclude_if=lambda v: v is None)
    image: MediaAssetId | None = Field(default=None, exclude_if=lambda v: v is None)


class ChannelState(FrozenModel):
    """Deterministic orchestration bookkeeping for the main stage."""

    #: Sequence of the last seat contribution the channel judge evaluated.
    judged_seq: int = 0
    #: Speakers suspended when the judge handed the floor back to the GM.
    paused_queue: tuple[SeatId, ...] = ()
    judge_reason: str = ""
    #: Last event sequence the backstage Director has accounted for.
    director_seq: int = 0


class Game(FrozenModel):
    id: GameId
    module_id: ModuleId
    module_version_id: ModuleVersionId
    title: str
    rules: str = ""
    rule_snapshot_id: RuleSnapshotId | None = None
    status: GameStatus = "active"
    pace: GamePace = "active"
    scene: Scene = Scene()
    pending_roll: PendingRoll | None = None
    pending_speakers: tuple[SeatId, ...] = ()
    #: Written only by the backstage Director; the front-stage GM reads it.
    director_brief: str = ""
    #: The one GM voice shared by the front-stage GM and the backstage Director.
    gm_persona: str = ""
    channel: ChannelState = ChannelState()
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
    #: Explicit modifier derivation for audit; empty values are omitted so stored rows stay byte-identical.
    basis: str = Field(default="", exclude_if=lambda v: not v)


class StateChange(FrozenModel):
    key: str
    value: JsonValue
    previous: JsonValue = None
    #: The seat holding the changed document, kept for audience hints.
    seat_id: SeatId | None = None
    seat_name: str = ""
    #: The changed document; empty for shared game state. Omitted when empty so older rows stay byte-identical.
    doc_key: str = Field(default="", exclude_if=lambda v: not v)
    doc_name: str = Field(default="", exclude_if=lambda v: not v)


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
    #: Playback beats of prose events; `text` keeps the same prose as clean Markdown.
    beats: tuple[str, ...] = Field(default=(), exclude_if=lambda v: not v)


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


class StateItem(FrozenModel):
    """A runtime attribute value: shared game state when `doc_key` is empty, otherwise a document attribute."""

    game_id: GameId
    doc_key: str = ""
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


StepKind = Literal["none", "roll", "judge", "gm", "seat"]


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
    #: Live attributes of the character document: frozen values overlaid by runtime state.
    state: tuple[StateItem, ...]
    images: dict[MediaAssetId, ImageView] = Field(default_factory=dict)


class DocumentState(FrozenModel):
    """Live attributes of an unseated document that has runtime state at this table."""

    doc_key: EntityId
    name: str
    state: tuple[StateItem, ...]


class WhisperThread(FrozenModel):
    seat_id: SeatId
    messages: tuple[GameEvent, ...]
    awaiting_gm: bool


class GmDesk(FrozenModel):
    """The GM desk shared by human and AI controllers."""

    seats: tuple[SeatDetail, ...]
    game_state: tuple[StateItem, ...]
    documents: tuple[DocumentState, ...] = ()
    threads: tuple[WhisperThread, ...]
    #: The front-stage GM scratchpad.
    notes: str = ""
    #: The backstage Director's brief, read-only at the table.
    director_brief: str = ""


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
    #: The persona shared by the front-stage GM and the backstage Director. Only the GM and the workspace owner,
    #: who may tune it from any seat, see it; it is null for everyone else.
    gm_persona: str | None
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
    """A revealed clue deduplicated across visible reveal events."""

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


class CalcResult(FrozenModel):
    code: str
    reason: str = ""
    result: JsonValue = None
    error: str = ""


ReplayView = Literal["owner", "public", "seat"]
