"""timeline 上下文的表：timelines / branches / acts。"""

from datetime import datetime
from typing import Self

from fireside_kernel.ids import ActId, BranchId, ChannelId
from fireside_timeline.domain.model import Act, ActStatus, Branch, BranchStatus, Scene, Timeline
from sqlalchemy import CheckConstraint, ForeignKey, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from fireside_store.orm.base import Base
from fireside_store.orm.types import JsonOf


class TimelineEntity(Base):
    __tablename__ = "timelines"

    channel_id: Mapped[ChannelId] = mapped_column(ForeignKey("channels.id"), primary_key=True)
    canon_branch_id: Mapped[BranchId | None] = mapped_column(default=None)
    root_act_id: Mapped[ActId | None] = mapped_column(default=None)

    def to_domain(self) -> Timeline:
        return Timeline(channel_id=self.channel_id, canon_branch_id=self.canon_branch_id, root_act_id=self.root_act_id)

    @classmethod
    def from_domain(cls, t: Timeline) -> Self:
        return cls(channel_id=t.channel_id, canon_branch_id=t.canon_branch_id, root_act_id=t.root_act_id)


class BranchEntity(Base):
    __tablename__ = "branches"
    __table_args__ = (
        CheckConstraint("status IN ('active','abandoned')", name="status"),
        Index("idx_branches_channel", "channel_id"),
    )

    id: Mapped[BranchId] = mapped_column(primary_key=True)
    channel_id: Mapped[ChannelId] = mapped_column(ForeignKey("channels.id"))
    name: Mapped[str]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    tip_act_id: Mapped[ActId | None] = mapped_column(default=None)
    forked_from_act_id: Mapped[ActId | None] = mapped_column(default=None)
    draft_act_id: Mapped[ActId | None] = mapped_column(unique=True, default=None)
    status: Mapped[BranchStatus] = mapped_column(Text, default="active", server_default=text("'active'"))

    def to_domain(self) -> Branch:
        return Branch(
            id=self.id,
            channel_id=self.channel_id,
            name=self.name,
            tip_act_id=self.tip_act_id,
            forked_from_act_id=self.forked_from_act_id,
            draft_act_id=self.draft_act_id,
            status=self.status,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )

    @classmethod
    def from_domain(cls, b: Branch) -> Self:
        return cls(
            id=b.id,
            channel_id=b.channel_id,
            name=b.name,
            created_at=b.created_at,
            updated_at=b.updated_at,
            tip_act_id=b.tip_act_id,
            forked_from_act_id=b.forked_from_act_id,
            draft_act_id=b.draft_act_id,
            status=b.status,
        )


class ActEntity(Base):
    __tablename__ = "acts"
    __table_args__ = (
        CheckConstraint("status IN ('draft','committed','discarded')", name="status"),
        CheckConstraint("scene_json IS NULL OR json_valid(scene_json)", name="scene_json"),
        Index("idx_acts_channel", "channel_id"),
        Index("idx_acts_parent", "parent_act_id"),
        Index("idx_acts_branch_status", "branch_id", "status"),
        Index("uq_acts_branch_draft", "branch_id", unique=True, sqlite_where=text("status = 'draft'")),
    )

    id: Mapped[ActId] = mapped_column(primary_key=True)
    channel_id: Mapped[ChannelId] = mapped_column(ForeignKey("channels.id"))
    depth: Mapped[int]
    branch_id: Mapped[BranchId] = mapped_column(ForeignKey("branches.id"))
    status: Mapped[ActStatus] = mapped_column(Text)
    created_at: Mapped[datetime]
    parent_act_id: Mapped[ActId | None] = mapped_column(ForeignKey("acts.id"), default=None)
    title: Mapped[str | None] = mapped_column(default=None)
    scene: Mapped[Scene | None] = mapped_column("scene_json", JsonOf(Scene | None), default=None)
    committed_at: Mapped[datetime | None] = mapped_column(default=None)

    def to_domain(self) -> Act:
        return Act(
            id=self.id,
            channel_id=self.channel_id,
            parent_act_id=self.parent_act_id,
            depth=self.depth,
            branch_id=self.branch_id,
            status=self.status,
            title=self.title,
            scene=self.scene,
            created_at=self.created_at,
            committed_at=self.committed_at,
        )

    @classmethod
    def from_domain(cls, a: Act) -> Self:
        return cls(
            id=a.id,
            channel_id=a.channel_id,
            depth=a.depth,
            branch_id=a.branch_id,
            status=a.status,
            created_at=a.created_at,
            parent_act_id=a.parent_act_id,
            title=a.title,
            scene=a.scene,
            committed_at=a.committed_at,
        )


__all__ = ["ActEntity", "BranchEntity", "TimelineEntity"]
