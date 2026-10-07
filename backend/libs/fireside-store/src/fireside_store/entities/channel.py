"""channel 上下文的表：channels / seats / sub_channels / sub_channel_members / events / event_audience。"""

from dataclasses import replace
from datetime import datetime
from typing import Literal, Self

from fireside_channel.domain.model import (
    Author,
    AuthorKind,
    Channel,
    ChannelSettings,
    ChannelStatus,
    Content,
    Event,
    EventKind,
    Occupant,
    OccupantKind,
    Seat,
    SeatRole,
    SubChannel,
    SubChannelKind,
)
from fireside_channel.domain.permissions.matrix import PermissionMatrix
from fireside_kernel.ids import ActId, ChannelId, EntityId, EventId, RunId, SeatId, SubChannelId, WorldId
from fireside_kernel.triple import Triple
from sqlalchemy import CheckConstraint, ForeignKey, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from fireside_store.orm.base import Base
from fireside_store.orm.types import JsonOf


class ChannelEntity(Base):
    __tablename__ = "channels"
    __table_args__ = (
        CheckConstraint("status IN ('active','completed','archived')", name="status"),
        CheckConstraint("json_valid(permissions_json)", name="permissions_json"),
        CheckConstraint("json_valid(settings_json)", name="settings_json"),
        Index("idx_channels_world", "world_id"),
    )

    id: Mapped[ChannelId] = mapped_column(primary_key=True)
    world_id: Mapped[WorldId] = mapped_column(ForeignKey("worlds.id"))
    title: Mapped[str]
    permissions: Mapped[PermissionMatrix] = mapped_column("permissions_json", JsonOf(PermissionMatrix))
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    status: Mapped[ChannelStatus] = mapped_column(Text, default="active", server_default=text("'active'"))
    settings: Mapped[ChannelSettings] = mapped_column(
        "settings_json", JsonOf(ChannelSettings), default_factory=ChannelSettings, server_default=text("'{}'")
    )

    def to_domain(self) -> Channel:
        return Channel(
            id=self.id,
            world_id=self.world_id,
            title=self.title,
            permissions=self.permissions,
            status=self.status,
            settings=self.settings,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )

    @classmethod
    def from_domain(cls, c: Channel) -> Self:
        return cls(
            id=c.id,
            world_id=c.world_id,
            title=c.title,
            permissions=c.permissions,
            created_at=c.created_at,
            updated_at=c.updated_at,
            status=c.status,
            settings=c.settings,
        )


class SeatEntity(Base):
    __tablename__ = "seats"
    __table_args__ = (
        CheckConstraint("role IN ('character','driver')", name="role"),
        CheckConstraint("occupant_kind IN ('agent','human','vacant')", name="occupant_kind"),
        CheckConstraint("json_valid(occupant_json)", name="occupant_json"),
        CheckConstraint("(role = 'driver') = (entity_id IS NULL)", name="driver_has_no_entity"),
        Index("uq_seats_driver", "channel_id", unique=True, sqlite_where=text("role = 'driver'")),
        Index("uq_seats_entity", "channel_id", "entity_id", unique=True, sqlite_where=text("entity_id IS NOT NULL")),
        Index("idx_seats_channel", "channel_id", "sort_order"),
    )

    id: Mapped[SeatId] = mapped_column(primary_key=True)
    channel_id: Mapped[ChannelId] = mapped_column(ForeignKey("channels.id"))
    role: Mapped[SeatRole] = mapped_column(Text)
    occupant_kind: Mapped[OccupantKind] = mapped_column(Text)
    sort_order: Mapped[int]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    entity_id: Mapped[EntityId | None] = mapped_column(default=None)
    occupant: Mapped[Occupant] = mapped_column(
        "occupant_json", JsonOf(Occupant), default_factory=Occupant, server_default=text("'{}'")
    )

    def to_domain(self) -> Seat:
        # occupant_kind 列是权威（索引与约束看它），JSON 里的 kind 只是副本
        return Seat(
            id=self.id,
            channel_id=self.channel_id,
            role=self.role,
            entity_id=self.entity_id,
            occupant=replace(self.occupant, kind=self.occupant_kind),
            sort_order=self.sort_order,
            created_at=self.created_at,
        )

    @classmethod
    def from_domain(cls, s: Seat, *, updated_at: datetime) -> Self:
        return cls(
            id=s.id,
            channel_id=s.channel_id,
            role=s.role,
            occupant_kind=s.occupant.kind,
            sort_order=s.sort_order,
            created_at=s.created_at,
            updated_at=updated_at,
            entity_id=s.entity_id,
            occupant=s.occupant,
        )


class SubChannelEntity(Base):
    __tablename__ = "sub_channels"
    __table_args__ = (
        CheckConstraint("kind IN ('private','director','adjudication','ooc')", name="kind"),
        CheckConstraint("status IN ('open','closed')", name="status"),
        CheckConstraint("opened_by IN ('driver','agent_request')", name="opened_by"),
        CheckConstraint("cue_level IN ('none','observable_cue')", name="cue_level"),
        Index("idx_sub_channels_act", "act_id", "status"),
    )

    id: Mapped[SubChannelId] = mapped_column(primary_key=True)
    channel_id: Mapped[ChannelId] = mapped_column(ForeignKey("channels.id"))
    act_id: Mapped[ActId] = mapped_column(ForeignKey("acts.id"))
    kind: Mapped[SubChannelKind] = mapped_column(Text)
    status: Mapped[Literal["open", "closed"]] = mapped_column(Text)
    opened_by: Mapped[Literal["driver", "agent_request"]] = mapped_column(Text)
    created_at: Mapped[datetime]
    cue_level: Mapped[Literal["none", "observable_cue"]] = mapped_column(
        Text, default="none", server_default=text("'none'")
    )
    place_hint: Mapped[str | None] = mapped_column(default=None)
    summary_event_id: Mapped[EventId | None] = mapped_column(default=None)
    run_id: Mapped[RunId | None] = mapped_column(default=None)
    closed_at: Mapped[datetime | None] = mapped_column(default=None)

    def to_domain(self, member_seat_ids: tuple[SeatId, ...]) -> SubChannel:
        return SubChannel(
            id=self.id,
            channel_id=self.channel_id,
            act_id=self.act_id,
            kind=self.kind,
            member_seat_ids=member_seat_ids,
            status=self.status,
            opened_by=self.opened_by,
            cue_level=self.cue_level,
            place_hint=self.place_hint,
            summary_event_id=self.summary_event_id,
            run_id=self.run_id,
            created_at=self.created_at,
            closed_at=self.closed_at,
        )

    @classmethod
    def from_domain(cls, s: SubChannel) -> Self:
        return cls(
            id=s.id,
            channel_id=s.channel_id,
            act_id=s.act_id,
            kind=s.kind,
            status=s.status,
            opened_by=s.opened_by,
            created_at=s.created_at,
            cue_level=s.cue_level,
            place_hint=s.place_hint,
            summary_event_id=s.summary_event_id,
            run_id=s.run_id,
            closed_at=s.closed_at,
        )


class SubChannelMemberEntity(Base):
    __tablename__ = "sub_channel_members"

    sub_channel_id: Mapped[SubChannelId] = mapped_column(
        ForeignKey("sub_channels.id", ondelete="CASCADE"), primary_key=True
    )
    seat_id: Mapped[SeatId] = mapped_column(ForeignKey("seats.id"), primary_key=True)


class EventEntity(Base):
    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('narration','speech','action','direction_note','degraded_summary',"
            "'adjudication_process','adjudication_result','ooc','system','request',"
            "'inner_monologue')",
            name="kind",
        ),
        CheckConstraint("author_kind IN ('seat','driver','system')", name="author_kind"),
        CheckConstraint("structured_json IS NULL OR json_valid(structured_json)", name="structured_json"),
        CheckConstraint("json_valid(audience_json) AND json_array_length(audience_json) > 0", name="audience_json"),
        CheckConstraint("(author_kind = 'seat') = (author_seat_id IS NOT NULL)", name="seat_author_has_seat"),
        CheckConstraint(
            "kind != 'inner_monologue' OR (author_kind = 'seat' AND json_array_length(audience_json) = 1"
            " AND json_extract(audience_json, '$[0]') = author_seat_id)",
            name="inner_monologue_private",
        ),
        Index("uq_events_act_seq", "act_id", "seq", unique=True),
        Index("idx_events_channel_act", "channel_id", "act_id", "seq"),
        Index("idx_events_sub", "sub_channel_id"),
        Index("idx_events_run", "run_id"),
    )

    id: Mapped[EventId] = mapped_column(primary_key=True)
    channel_id: Mapped[ChannelId] = mapped_column(ForeignKey("channels.id"))
    act_id: Mapped[ActId] = mapped_column(ForeignKey("acts.id"))
    seq: Mapped[int]
    kind: Mapped[EventKind] = mapped_column(Text)
    author_kind: Mapped[AuthorKind] = mapped_column(Text)
    text: Mapped[str]
    audience: Mapped[tuple[SeatId, ...]] = mapped_column("audience_json", JsonOf(tuple[SeatId, ...]))
    created_at: Mapped[datetime]
    sub_channel_id: Mapped[SubChannelId | None] = mapped_column(ForeignKey("sub_channels.id"), default=None)
    author_seat_id: Mapped[SeatId | None] = mapped_column(ForeignKey("seats.id"), default=None)
    structured: Mapped[Triple | None] = mapped_column("structured_json", JsonOf(Triple | None), default=None)
    run_id: Mapped[RunId | None] = mapped_column(default=None)

    def to_domain(self, sub_channel_kind: str | None = None) -> Event:
        return Event(
            id=self.id,
            channel_id=self.channel_id,
            sub_channel_id=self.sub_channel_id,
            act_id=self.act_id,
            seq=self.seq,
            kind=self.kind,
            author=Author(kind=self.author_kind, seat_id=self.author_seat_id),
            content=Content(text=self.text, structured=self.structured),
            audience_seat_ids=tuple(self.audience),
            run_id=self.run_id,
            created_at=self.created_at,
            sub_channel_kind=sub_channel_kind,
        )

    @classmethod
    def from_domain(cls, e: Event) -> Self:
        return cls(
            id=e.id,
            channel_id=e.channel_id,
            act_id=e.act_id,
            seq=e.seq,
            kind=e.kind,
            author_kind=e.author.kind,
            text=e.content.text,
            audience=tuple(e.audience_seat_ids),
            created_at=e.created_at,
            sub_channel_id=e.sub_channel_id,
            author_seat_id=e.author.seat_id if e.author.kind == "seat" else None,
            structured=e.content.structured,
            run_id=e.run_id,
        )


class EventAudienceEntity(Base):
    __tablename__ = "event_audience"
    __table_args__ = (Index("idx_event_audience_seat", "seat_id"),)

    event_id: Mapped[EventId] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), primary_key=True)
    seat_id: Mapped[SeatId] = mapped_column(ForeignKey("seats.id"), primary_key=True)


__all__ = [
    "ChannelEntity",
    "EventAudienceEntity",
    "EventEntity",
    "SeatEntity",
    "SubChannelEntity",
    "SubChannelMemberEntity",
]
