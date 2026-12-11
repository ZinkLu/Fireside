"""Durable game state and seat sessions."""

from datetime import datetime
from typing import Self

from pydantic import JsonValue
from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from fireside.models.ids import (
    EntityId,
    GameEventId,
    GameId,
    ModuleId,
    ModuleVersionId,
    PrincipalId,
    RuleSnapshotId,
    SeatId,
)
from fireside.models.play import (
    ChannelState,
    EventDetail,
    EventKind,
    EventVisibility,
    FloorAction,
    Game,
    GameEvent,
    GamePace,
    GameReadingCursor,
    GameStatus,
    Occupant,
    OccupantKind,
    Scene,
    Seat,
    SeatAgentSession,
    SeatRole,
    StateItem,
)
from fireside.store.orm.base import Base
from fireside.store.orm.types import JsonOf

#: An active game's floor queue is never empty and ends with the GM sentinel; an ended game's queue is empty.
FLOOR_QUEUE_TAIL = (
    "CASE json_array_length(floor_queue_json) WHEN 0 THEN status = 'ended' "
    "ELSE status = 'active' AND json_extract(floor_queue_json, "
    "'$[' || (json_array_length(floor_queue_json) - 1) || '].kind') = 'gm' END"
)


class GameEntity(Base):
    __tablename__ = "games"
    __table_args__ = (
        CheckConstraint("status IN ('active','ended')", name="status"),
        CheckConstraint("pace IN ('active','paused')", name="pace"),
        CheckConstraint("json_valid(floor_queue_json)", name="floor_queue_json"),
        CheckConstraint(FLOOR_QUEUE_TAIL, name="floor_queue_tail"),
        CheckConstraint("json_valid(channel_json)", name="channel_json"),
        Index("idx_games_module", "module_id"),
        Index("idx_games_recent", "updated_at", "id"),
        Index("idx_games_status_recent", "status", "updated_at", "id"),
        Index("uq_games_client_key", "client_key", unique=True),
    )

    id: Mapped[GameId] = mapped_column(Text, primary_key=True)
    module_id: Mapped[ModuleId] = mapped_column(Text)
    module_version_id: Mapped[ModuleVersionId] = mapped_column(Text, ForeignKey("module_versions.id"))
    title: Mapped[str]
    rules: Mapped[str]
    status: Mapped[GameStatus] = mapped_column(Text)
    pace: Mapped[GamePace] = mapped_column(Text)
    scene: Mapped[Scene] = mapped_column("scene_json", JsonOf(Scene), server_default=text("'{}'"))
    director_brief: Mapped[str] = mapped_column(server_default=text("''"))
    gm_persona: Mapped[str] = mapped_column(server_default=text("''"))
    channel: Mapped[ChannelState] = mapped_column("channel_json", JsonOf(ChannelState), server_default=text("'{}'"))
    floor_queue: Mapped[tuple[FloorAction, ...]] = mapped_column("floor_queue_json", JsonOf(tuple[FloorAction, ...]))
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    rule_snapshot_id: Mapped[RuleSnapshotId | None] = mapped_column(Text, ForeignKey("rule_snapshots.id"), default=None)
    client_key: Mapped[str | None] = mapped_column(default=None)

    def to_domain(self) -> Game:
        return Game(
            id=self.id,
            module_id=self.module_id,
            module_version_id=self.module_version_id,
            title=self.title,
            rules=self.rules,
            rule_snapshot_id=self.rule_snapshot_id,
            status=self.status,
            pace=self.pace,
            scene=self.scene,
            director_brief=self.director_brief,
            gm_persona=self.gm_persona,
            channel=self.channel,
            floor_queue=tuple(self.floor_queue),
            client_key=self.client_key,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )

    @classmethod
    def from_domain(cls, value: Game) -> Self:
        return cls(
            id=value.id,
            module_id=value.module_id,
            module_version_id=value.module_version_id,
            title=value.title,
            rules=value.rules,
            status=value.status,
            pace=value.pace,
            scene=value.scene,
            director_brief=value.director_brief,
            gm_persona=value.gm_persona,
            channel=value.channel,
            floor_queue=value.floor_queue,
            created_at=value.created_at,
            updated_at=value.updated_at,
            rule_snapshot_id=value.rule_snapshot_id,
            client_key=value.client_key,
        )


class SeatEntity(Base):
    __tablename__ = "seats"
    __table_args__ = (
        CheckConstraint("role IN ('gm','player','npc')", name="role"),
        CheckConstraint("occupant_kind IN ('ai','human')", name="occupant_kind"),
        CheckConstraint("json_valid(aliases_json)", name="aliases_json"),
        Index("uq_seats_controller", "game_id", "occupant_principal_id", unique=True),
        Index("idx_seats_game", "game_id", "sort_order"),
        Index("idx_seats_principal", "occupant_principal_id"),
        Index("uq_seats_game_gm", "game_id", unique=True, sqlite_where=text("role = 'gm'")),
    )

    id: Mapped[SeatId] = mapped_column(Text, primary_key=True)
    game_id: Mapped[GameId] = mapped_column(Text, ForeignKey("games.id", ondelete="CASCADE"))
    role: Mapped[SeatRole] = mapped_column(Text)
    name: Mapped[str]
    aliases: Mapped[tuple[str, ...]] = mapped_column("aliases_json", JsonOf(tuple[str, ...]))
    summary: Mapped[str]
    body_markdown: Mapped[str]
    note: Mapped[str]
    model_id: Mapped[str | None]
    occupant_kind: Mapped[OccupantKind] = mapped_column(Text)
    occupant_name: Mapped[str]
    on_scene: Mapped[bool] = mapped_column(server_default=text("1"))
    sort_order: Mapped[int]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    entity_id: Mapped[EntityId | None] = mapped_column(Text, default=None)
    occupant_principal_id: Mapped[PrincipalId | None] = mapped_column(Text, default=None)

    def to_domain(self) -> Seat:
        return Seat(
            id=self.id,
            game_id=self.game_id,
            role=self.role,
            name=self.name,
            aliases=tuple(self.aliases),
            entity_id=self.entity_id,
            summary=self.summary,
            body_markdown=self.body_markdown,
            note=self.note,
            model_id=self.model_id,
            occupant=Occupant(
                kind=self.occupant_kind, principal_id=self.occupant_principal_id, display_name=self.occupant_name
            ),
            on_scene=self.on_scene,
            sort_order=self.sort_order,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )

    @classmethod
    def from_domain(cls, value: Seat) -> Self:
        return cls(
            id=value.id,
            game_id=value.game_id,
            role=value.role,
            name=value.name,
            aliases=value.aliases,
            summary=value.summary,
            body_markdown=value.body_markdown,
            note=value.note,
            model_id=value.model_id,
            occupant_kind=value.occupant.kind,
            occupant_name=value.occupant.display_name,
            on_scene=value.on_scene,
            sort_order=value.sort_order,
            created_at=value.created_at,
            updated_at=value.updated_at,
            entity_id=value.entity_id,
            occupant_principal_id=value.occupant.principal_id,
        )


class GameEventEntity(Base):
    """An immutable event with a per-game sequence number."""

    __tablename__ = "game_events"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('narration','speech','action','roll','state','scene','whisper',"
            "'reveal','system','note','ooc','calculation')",
            name="kind",
        ),
        CheckConstraint("seq >= 1", name="seq"),
        CheckConstraint("json_valid(visibility_json)", name="visibility_json"),
        CheckConstraint("json_valid(detail_json)", name="detail_json"),
        UniqueConstraint("game_id", "seq", name="uq_game_events_seq"),
        UniqueConstraint("game_id", "client_key", name="uq_game_events_client_key"),
    )

    id: Mapped[GameEventId] = mapped_column(Text, primary_key=True)
    game_id: Mapped[GameId] = mapped_column(Text, ForeignKey("games.id", ondelete="CASCADE"))
    seq: Mapped[int]
    kind: Mapped[EventKind] = mapped_column(Text)
    text: Mapped[str]
    visibility: Mapped[EventVisibility] = mapped_column("visibility_json", JsonOf(EventVisibility))
    detail: Mapped[EventDetail] = mapped_column("detail_json", JsonOf(EventDetail))
    created_at: Mapped[datetime]
    author_seat_id: Mapped[SeatId | None] = mapped_column(Text, default=None)
    client_key: Mapped[str | None] = mapped_column(default=None)

    def to_domain(self) -> GameEvent:
        return GameEvent(
            id=self.id,
            game_id=self.game_id,
            seq=self.seq,
            kind=self.kind,
            text=self.text,
            author_seat_id=self.author_seat_id,
            visibility=self.visibility,
            detail=self.detail,
            client_key=self.client_key,
            created_at=self.created_at,
        )

    @classmethod
    def from_domain(cls, value: GameEvent) -> Self:
        return cls(
            id=value.id,
            game_id=value.game_id,
            seq=value.seq,
            kind=value.kind,
            text=value.text,
            visibility=value.visibility,
            detail=value.detail,
            created_at=value.created_at,
            author_seat_id=value.author_seat_id,
            client_key=value.client_key,
        )


class GameReadingCursorEntity(Base):
    """Last completely read story event for an authenticated principal."""

    __tablename__ = "game_reading_cursors"
    __table_args__ = (CheckConstraint("last_read_seq >= 0", name="last_read_seq"),)

    game_id: Mapped[GameId] = mapped_column(Text, ForeignKey("games.id", ondelete="CASCADE"), primary_key=True)
    principal_id: Mapped[PrincipalId] = mapped_column(
        Text, ForeignKey("principals.id", ondelete="CASCADE"), primary_key=True
    )
    last_read_seq: Mapped[int]
    updated_at: Mapped[datetime]

    def to_domain(self) -> GameReadingCursor:
        return GameReadingCursor(
            game_id=self.game_id,
            principal_id=self.principal_id,
            last_read_seq=self.last_read_seq,
            updated_at=self.updated_at,
        )


class GameStateEntity(Base):
    """Game runtime overlay: document attributes under their entity ID, and legacy shared state under an empty
    doc_key."""

    __tablename__ = "game_state"

    game_id: Mapped[GameId] = mapped_column(Text, ForeignKey("games.id", ondelete="CASCADE"), primary_key=True)
    doc_key: Mapped[str] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[JsonValue] = mapped_column(JsonOf(JsonValue), nullable=True)
    updated_at: Mapped[datetime]

    def to_domain(self) -> StateItem:
        return StateItem(
            game_id=self.game_id,
            doc_key=self.doc_key,
            key=self.key,
            value=self.value,
            updated_at=self.updated_at,
        )

    @classmethod
    def from_domain(cls, value: StateItem) -> Self:
        return cls(
            game_id=value.game_id,
            doc_key=value.doc_key,
            key=value.key,
            value=value.value,
            updated_at=value.updated_at,
        )


class SeatAgentSessionEntity(Base):
    __tablename__ = "seat_agent_sessions"
    __table_args__ = (
        CheckConstraint("last_synced_seq >= 0", name="last_synced_seq"),
        CheckConstraint("brief_seq >= 0", name="brief_seq"),
        CheckConstraint("input_seq >= 0", name="input_seq"),
    )

    seat_id: Mapped[SeatId] = mapped_column(Text, ForeignKey("seats.id", ondelete="CASCADE"), primary_key=True)
    model_id: Mapped[str]
    last_synced_seq: Mapped[int]
    brief_seq: Mapped[int] = mapped_column(server_default=text("0"))
    input_seq: Mapped[int] = mapped_column(server_default=text("0"))

    def to_domain(self, messages_json: str) -> SeatAgentSession:
        return SeatAgentSession(
            seat_id=self.seat_id,
            model_id=self.model_id,
            last_synced_seq=self.last_synced_seq,
            input_seq=self.input_seq,
            messages_json=messages_json,
            brief_seq=self.brief_seq,
        )


class SeatAgentInstructionsEntity(Base):
    """One exact instruction string, shared by the active requests that used it."""

    __tablename__ = "seat_agent_instructions"

    seat_id: Mapped[SeatId] = mapped_column(
        Text, ForeignKey("seat_agent_sessions.seat_id", ondelete="CASCADE"), primary_key=True
    )
    key: Mapped[str] = mapped_column(primary_key=True)
    content: Mapped[str]


class SeatAgentMessageEntity(Base):
    """One message in the active window; a normal turn inserts only its new messages."""

    __tablename__ = "seat_agent_messages"
    __table_args__ = (
        CheckConstraint("position >= 0", name="position"),
        CheckConstraint("json_valid(message_json)", name="message_json"),
        ForeignKeyConstraint(
            ["seat_id", "instructions_key"], ["seat_agent_instructions.seat_id", "seat_agent_instructions.key"]
        ),
    )

    seat_id: Mapped[SeatId] = mapped_column(
        Text, ForeignKey("seat_agent_sessions.seat_id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(primary_key=True)
    message_json: Mapped[str]
    instructions_key: Mapped[str | None]
