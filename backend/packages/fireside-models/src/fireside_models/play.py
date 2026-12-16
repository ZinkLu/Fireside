"""Immutable game facts and seat-local runtime data."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Annotated, Any, Literal, Self, override

from pydantic import Field, JsonValue, model_validator

from fireside_models.base import FrozenModel
from fireside_models.ids import (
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
from fireside_models.media import ImageView
from fireside_models.rule import PropertyKind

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
    """The roll at the head of the floor queue, as the table shows it to the roller and the GM."""

    seat_id: SeatId
    formula: str
    reason: str = ""
    comparator: RollComparator = ">="
    target: int | None = None
    #: How the modifier was derived; empty values are omitted so stored rows stay byte-identical.
    basis: str = Field(default="", exclude_if=lambda v: not v)


class SpeakAction(FrozenModel):
    """A seat's turn to speak or pass."""

    kind: Literal["speak"] = "speak"
    seat_id: SeatId


class RollAction(FrozenModel):
    """A check a seat owes, whoever controls the seat."""

    kind: Literal["roll"] = "roll"
    seat_id: SeatId
    formula: str
    reason: str = ""
    comparator: RollComparator = ">="
    target: int | None = None
    #: How the modifier was derived.
    basis: str = ""

    @property
    def pending(self) -> PendingRoll:
        """This request as the table shows it."""
        return PendingRoll(
            seat_id=self.seat_id,
            formula=self.formula,
            reason=self.reason,
            comparator=self.comparator,
            target=self.target,
            basis=self.basis,
        )


class VoiceAction(FrozenModel):
    """An unseated figure's turn to speak, which the Narrator voices in a single forked turn of its own session.

    `name` is the speaker label everyone on scene reads; `doc` is the module character document the name matched
    uniquely, which supplies the portrait, and None for an improvised figure.
    """

    kind: Literal["voice"] = "voice"
    name: str
    doc: EntityId | None = None


class GmAction(FrozenModel):
    """The GM holds the floor.

    The system keeps exactly one at the tail of an active game's queue; no GM tool or route enqueues it.
    """

    kind: Literal["gm"] = "gm"


#: What waits on the floor ahead of the GM: a seated character's turn or check, or an unseated figure's line.
WaitingAction = Annotated[SpeakAction | RollAction | VoiceAction, Field(discriminator="kind")]
#: One entry of the floor queue.
FloorAction = Annotated[SpeakAction | RollAction | VoiceAction | GmAction, Field(discriminator="kind")]


class Scene(FrozenModel):
    title: str = ""
    time: str = ""
    #: Empty place and image are omitted from `model_dump()` so existing rows stay byte-identical.
    place: EntityId | None = Field(default=None, exclude_if=lambda v: v is None)
    image: MediaAssetId | None = Field(default=None, exclude_if=lambda v: v is None)


class ChannelState(FrozenModel):
    """Deterministic orchestration bookkeeping for the main stage."""

    #: First event of the seat turn the Judge must rule on before the next queued action; 0 when none is due.
    unjudged_seq: int = 0
    #: Waiting actions suspended when the Judge handed the floor back to the Narrator.
    paused_queue: tuple[WaitingAction, ...] = ()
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
    #: The one floor, consumed strictly from the head: the actions seats owe in order, closed by the GM sentinel.
    #: An active game's queue is never empty and ends with its only `GmAction`; only ending the game empties it.
    floor_queue: tuple[FloorAction, ...] = Field(
        default_factory=lambda data: () if data.get("status") == "ended" else (GmAction(),)
    )
    #: Written only by the backstage Director; the front-stage Narrator reads it.
    director_brief: str = ""
    #: The World Interpreter persona shared by the Narrator and Director, fixed when the game opens.
    gm_persona: str = ""
    channel: ChannelState = ChannelState()
    client_key: str | None = None
    created_at: datetime
    updated_at: datetime

    @property
    def floor_head(self) -> FloorAction | None:
        """Who holds the floor now; None once the game has ended."""
        return self.floor_queue[0] if self.floor_queue else None

    @property
    def waiting(self) -> tuple[WaitingAction, ...]:
        """The actions still queued ahead of the GM."""
        return tuple(action for action in self.floor_queue if not isinstance(action, GmAction))

    def _floor_fault(self) -> str | None:
        if self.status == "ended":
            return "An ended game has no floor queue." if self.floor_queue else None
        sentinels = [index for index, action in enumerate(self.floor_queue) if isinstance(action, GmAction)]
        if sentinels != [len(self.floor_queue) - 1]:
            return "An active game's floor queue ends with its only GM action."
        return None

    @model_validator(mode="after")
    def _floor_ends_with_the_gm(self) -> Self:
        if fault := self._floor_fault():
            raise ValueError(fault)
        return self

    @override
    def model_copy(self, *, update: Mapping[str, Any] | None = None, deep: bool = False) -> Self:
        # Copies skip Pydantic validation, so the floor invariant is checked here as well.
        copied = super().model_copy(update=update, deep=deep)
        if fault := copied._floor_fault():
            raise ValueError(fault)
        return copied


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
    #: The changed document; empty only in events recorded while tables still kept shared game state. Omitted when
    #: empty so older rows stay byte-identical.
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
    #: Legacy playback beats, read only: events stored while prose was split with `///` keep them for replay. New
    #: events never write them; readers split `text` into reading beats at blank lines instead.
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
    """A runtime value of the attribute `key` of the module document `doc_key` names.

    A stored row with an empty `doc_key` is shared game state from before tables kept every value on a document. Play
    ignores it; only an owner's replay export still lists it.
    """

    game_id: GameId
    doc_key: str = ""
    key: str
    value: JsonValue
    updated_at: datetime


class SeatTurnCursor(FrozenModel):
    """The stage events and Director briefs delivered to a seat."""

    seat_id: SeatId
    #: The event horizon the conversation has accounted for: everything committed before its last turn was saved,
    #: that turn's own events included. A turn's tool keys derive from it, so every attempt at one turn shares them and
    #: the next turn, which starts past the last one's events, never does.
    last_synced_seq: int
    #: The last event its last turn received as input. Stage events another writer committed after it, while that turn
    #: ran, are still new to the conversation even before last_synced_seq.
    input_seq: int
    #: Director briefs up to this sequence number have reached the conversation. Briefs travel outside the stage
    #: events, so one written during a Narrator beat still reaches the next beat after the horizon has moved past it.
    brief_seq: int = 0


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


#: The next main-stage step: an AI seat's roll, the Judge, a Narrator beat, an AI seat's turn, or the Narrator
#: voicing the unseated figure at the head of the floor queue.
StepKind = Literal["none", "roll", "judge", "gm", "seat", "voice"]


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


class CardField(FrozenModel):
    key: str
    group: str
    kind: PropertyKind


class TableUiView(FrozenModel):
    version: Literal[1] = 1
    xml: str
    assets: dict[str, ImageView]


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
    state_fields: tuple[CardField, ...] = ()
    state_aliases: dict[str, str] = Field(default_factory=dict)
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
    documents: tuple[DocumentState, ...] = ()
    threads: tuple[WhisperThread, ...]
    #: The host scratchpad shared by the Narrator and the human GM desk.
    notes: str = ""
    #: The backstage Director's brief, read-only at the table.
    director_brief: str = ""


class GameView(FrozenModel):
    table_ui: TableUiView | None = None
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
    #: The roll at the head of the floor queue; rolls queued behind it appear one at a time as each is fulfilled.
    pending_roll: PendingRoll | None
    #: The seats queued to speak, in order. Empty while the Judge still decides whether the Narrator steps in, and
    #: while the Narrator voices an unseated figure at the head of the queue: no seat holds the floor then.
    pending_speakers: tuple[SeatId, ...]
    seats: tuple[SeatPublic, ...]
    my_seat_id: SeatId | None
    me: SeatDetail | None
    gm: GmDesk | None
    #: The persona shared by the Narrator and Director, fixed when the game opens and read-only here. Only the host
    #: seat and the workspace owner, from any seat, see it; it is null for everyone else.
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


class CalcEdit(FrozenModel):
    """A runtime value a calculation's set_doc call asks for: the attribute key of the module document doc names. A
    value of None clears the runtime value, so the frozen attribute shows again."""

    doc: str
    key: str
    value: JsonValue = None


class CalcResult(FrozenModel):
    """A calculation's value, or the error that stopped it, and the edits its set_doc calls recorded, in call
    order."""

    code: str
    reason: str = ""
    result: JsonValue = None
    error: str = ""
    edits: tuple[CalcEdit, ...] = ()


ReplayView = Literal["owner", "public", "seat"]
