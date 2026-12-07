"""Durable game state and seat sessions."""

from datetime import datetime
from typing import Self

from pydantic import JsonValue
from sqlalchemy import CheckConstraint, ForeignKey, Index, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from fireside.models.ids import (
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
from fireside.models.play import (
    EventDetail,
    EventKind,
    EventVisibility,
    Game,
    GameEvent,
    GamePace,
    GameReadingCursor,
    GameStatus,
    KnowledgeEntry,
    KnowledgeSource,
    Occupant,
    OccupantKind,
    PendingRoll,
    Scene,
    Seat,
    SeatAgentSession,
    SeatRole,
    StateItem,
)
from fireside.store.orm.base import Base
from fireside.store.orm.types import JsonOf


class GameEntity(Base):
    __tablename__ = "games"
    __table_args__ = (
        CheckConstraint("status IN ('active','ended')", name="status"),
        CheckConstraint("pace IN ('free','turns','paused')", name="pace"),
        CheckConstraint("json_valid(pending_speakers_json)", name="pending_speakers_json"),
        CheckConstraint("pending_roll_json IS NULL OR json_valid(pending_roll_json)", name="pending_roll_json"),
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
    plan: Mapped[str]
    pending_speakers: Mapped[tuple[SeatId, ...]] = mapped_column("pending_speakers_json", JsonOf(tuple[str, ...]))
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    pending_roll: Mapped[PendingRoll | None] = mapped_column("pending_roll_json", JsonOf(PendingRoll), default=None)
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
            plan=self.plan,
            pending_roll=self.pending_roll,
            pending_speakers=tuple(self.pending_speakers),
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
            plan=value.plan,
            pending_speakers=value.pending_speakers,
            created_at=value.created_at,
            updated_at=value.updated_at,
            pending_roll=value.pending_roll,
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


class GameKnowledgeEntity(Base):
    __tablename__ = "game_knowledge"
    __table_args__ = (
        CheckConstraint("source IN ('self','revealed')", name="source"),
        Index("idx_game_knowledge_seat", "seat_id"),
        Index("uq_game_knowledge_client_key", "game_id", "client_key", unique=True),
    )

    id: Mapped[KnowledgeId] = mapped_column(Text, primary_key=True)
    game_id: Mapped[GameId] = mapped_column(Text, ForeignKey("games.id", ondelete="CASCADE"))
    seat_id: Mapped[SeatId] = mapped_column(Text, ForeignKey("seats.id", ondelete="CASCADE"))
    title: Mapped[str]
    source: Mapped[KnowledgeSource] = mapped_column(Text)
    text: Mapped[str]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    entity_id: Mapped[EntityId | None] = mapped_column(Text, default=None)
    client_key: Mapped[str | None] = mapped_column(default=None)

    def to_domain(self) -> KnowledgeEntry:
        return KnowledgeEntry(
            id=self.id,
            game_id=self.game_id,
            seat_id=self.seat_id,
            title=self.title,
            source=self.source,
            text=self.text,
            entity_id=self.entity_id,
            client_key=self.client_key,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )

    @classmethod
    def from_domain(cls, value: KnowledgeEntry) -> Self:
        return cls(
            id=value.id,
            game_id=value.game_id,
            seat_id=value.seat_id,
            title=value.title,
            source=value.source,
            text=value.text,
            created_at=value.created_at,
            updated_at=value.updated_at,
            entity_id=value.entity_id,
            client_key=value.client_key,
        )


class GameStateEntity(Base):
    """Game-local structured state."""

    __tablename__ = "game_state"

    game_id: Mapped[GameId] = mapped_column(Text, ForeignKey("games.id", ondelete="CASCADE"), primary_key=True)
    seat_key: Mapped[str] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[JsonValue] = mapped_column(JsonOf(JsonValue), nullable=True)
    updated_at: Mapped[datetime]

    def to_domain(self) -> StateItem:
        return StateItem(
            game_id=self.game_id,
            seat_id=SeatId(self.seat_key) if self.seat_key else None,
            key=self.key,
            value=self.value,
            updated_at=self.updated_at,
        )

    @classmethod
    def from_domain(cls, value: StateItem) -> Self:
        return cls(
            game_id=value.game_id,
            seat_key=value.seat_id or "",
            key=value.key,
            value=value.value,
            updated_at=value.updated_at,
        )


class SeatAgentSessionEntity(Base):
    __tablename__ = "seat_agent_sessions"
    __table_args__ = (CheckConstraint("last_synced_seq >= 0", name="last_synced_seq"),)

    seat_id: Mapped[SeatId] = mapped_column(Text, ForeignKey("seats.id", ondelete="CASCADE"), primary_key=True)
    model_id: Mapped[str]
    last_synced_seq: Mapped[int]
    messages_json: Mapped[str]

    def to_domain(self) -> SeatAgentSession:
        return SeatAgentSession(
            seat_id=self.seat_id,
            model_id=self.model_id,
            last_synced_seq=self.last_synced_seq,
            messages_json=self.messages_json,
        )
