"""rehearsal 上下文的表：act_records / runs / advance_tasks。"""

from datetime import datetime
from typing import Self

from fireside_kernel.ids import ActId, BranchId, ChannelId, RunId, SeatId, TaskId
from fireside_rehearsal.domain.model import (
    ActPlan,
    ActRecord,
    ActRecordKind,
    AdvanceStatus,
    AdvanceTask,
    Awaiting,
    Direction,
    Run,
    RunCursor,
    RunError,
    RunStatus,
    Summary,
    Usage,
)
from sqlalchemy import CheckConstraint, ForeignKey, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from fireside_store.orm.base import Base
from fireside_store.orm.types import IntBool, JsonOf


class ActRecordEntity(Base):
    __tablename__ = "act_records"
    __table_args__ = (
        CheckConstraint("kind IN ('rehearsal','tidy')", name="kind"),
        CheckConstraint("direction_json IS NULL OR json_valid(direction_json)", name="direction_json"),
        CheckConstraint("json_valid(present_seat_ids_json)", name="present_seat_ids_json"),
        CheckConstraint("plan_json IS NULL OR json_valid(plan_json)", name="plan_json"),
        CheckConstraint("summary_json IS NULL OR json_valid(summary_json)", name="summary_json"),
        CheckConstraint("json_valid(usage_json)", name="usage_json"),
    )

    act_id: Mapped[ActId] = mapped_column(ForeignKey("acts.id"), primary_key=True)
    updated_at: Mapped[datetime]
    kind: Mapped[ActRecordKind] = mapped_column(Text, default="rehearsal", server_default=text("'rehearsal'"))
    direction: Mapped[Direction | None] = mapped_column("direction_json", JsonOf(Direction | None), default=None)
    present_seat_ids: Mapped[tuple[SeatId, ...]] = mapped_column(
        "present_seat_ids_json", JsonOf(tuple[str, ...]), default=(), server_default=text("'[]'")
    )
    plan: Mapped[ActPlan | None] = mapped_column("plan_json", JsonOf(ActPlan | None), default=None)
    summary: Mapped[Summary | None] = mapped_column("summary_json", JsonOf(Summary | None), default=None)
    usage: Mapped[Usage] = mapped_column(
        "usage_json", JsonOf(Usage), default_factory=Usage, server_default=text("'{}'")
    )
    is_key_act: Mapped[bool] = mapped_column(IntBool(), default=False, server_default=text("0"))

    def to_domain(self) -> ActRecord:
        return ActRecord(
            act_id=self.act_id,
            kind=self.kind,
            direction=self.direction,
            present_seat_ids=tuple(self.present_seat_ids),
            plan=self.plan,
            summary=self.summary,
            usage=self.usage,
            is_key_act=self.is_key_act,
        )

    @classmethod
    def from_domain(cls, r: ActRecord, *, updated_at: datetime) -> Self:
        return cls(
            act_id=r.act_id,
            updated_at=updated_at,
            kind=r.kind,
            direction=r.direction,
            present_seat_ids=tuple(r.present_seat_ids),
            plan=r.plan,
            summary=r.summary,
            usage=r.usage,
            is_key_act=r.is_key_act,
        )


class RunEntity(Base):
    __tablename__ = "runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued','running','awaiting_human','succeeded','failed','cancelled')", name="status"
        ),
        CheckConstraint("json_valid(plan_json)", name="plan_json"),
        Index("idx_runs_branch_status", "branch_id", "status"),
        Index("idx_runs_act", "act_id"),
        Index(
            "uq_runs_branch_active",
            "branch_id",
            unique=True,
            sqlite_where=text("status IN ('queued','running','awaiting_human')"),
        ),
    )

    id: Mapped[RunId] = mapped_column(primary_key=True)
    act_id: Mapped[ActId] = mapped_column(ForeignKey("acts.id"))
    channel_id: Mapped[ChannelId]
    branch_id: Mapped[BranchId] = mapped_column(ForeignKey("branches.id"))
    status: Mapped[RunStatus] = mapped_column(Text)
    plan: Mapped[ActPlan] = mapped_column("plan_json", JsonOf(ActPlan))
    created_at: Mapped[datetime]
    cursor: Mapped[RunCursor | None] = mapped_column("cursor_json", JsonOf(RunCursor | None), default=None)
    awaiting: Mapped[Awaiting | None] = mapped_column("awaiting_json", JsonOf(Awaiting | None), default=None)
    first_seq: Mapped[int | None] = mapped_column(default=None)
    last_seq: Mapped[int | None] = mapped_column(default=None)
    usage: Mapped[Usage] = mapped_column(
        "usage_json", JsonOf(Usage), default_factory=Usage, server_default=text("'{}'")
    )
    error: Mapped[RunError | None] = mapped_column("error_json", JsonOf(RunError | None), default=None)
    started_at: Mapped[datetime | None] = mapped_column(default=None)
    ended_at: Mapped[datetime | None] = mapped_column(default=None)

    def to_domain(self) -> Run:
        return Run(
            id=self.id,
            act_id=self.act_id,
            channel_id=self.channel_id,
            branch_id=self.branch_id,
            status=self.status,
            plan=self.plan,
            cursor=self.cursor,
            awaiting=self.awaiting,
            first_seq=self.first_seq,
            last_seq=self.last_seq,
            usage=self.usage,
            error=self.error,
            started_at=self.started_at,
            ended_at=self.ended_at,
            created_at=self.created_at,
        )

    @classmethod
    def from_domain(cls, r: Run) -> Self:
        return cls(
            id=r.id,
            act_id=r.act_id,
            channel_id=r.channel_id,
            branch_id=r.branch_id,
            status=r.status,
            plan=r.plan,
            created_at=r.created_at,
            cursor=r.cursor,
            awaiting=r.awaiting,
            first_seq=r.first_seq,
            last_seq=r.last_seq,
            usage=r.usage,
            error=r.error,
            started_at=r.started_at,
            ended_at=r.ended_at,
        )


class AdvanceTaskEntity(Base):
    __tablename__ = "advance_tasks"
    __table_args__ = (
        CheckConstraint("status IN ('queued','running','succeeded','failed','cancelled')", name="status"),
        CheckConstraint("json_valid(data_json)", name="data_json"),
        Index("idx_advance_tasks_branch", "branch_id", "status"),
    )

    id: Mapped[TaskId] = mapped_column(primary_key=True)
    branch_id: Mapped[BranchId]
    channel_id: Mapped[ChannelId]
    status: Mapped[AdvanceStatus] = mapped_column(Text)
    data: Mapped[AdvanceTask] = mapped_column("data_json", JsonOf(AdvanceTask))
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]


__all__ = ["ActRecordEntity", "AdvanceTaskEntity", "RunEntity"]
