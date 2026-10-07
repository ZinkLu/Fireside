"""insight 上下文的表：reminders。"""

from dataclasses import dataclass
from datetime import datetime
from typing import Self

from fireside_insight.domain.reminder import Reminder, ReminderKind, ReminderStatus, ReminderTiming
from fireside_kernel.ids import ActId, AnnotationId, ChannelId, EntityId, FactId, ReminderId
from sqlalchemy import CheckConstraint, ForeignKey, Index, Text
from sqlalchemy.orm import Mapped, mapped_column

from fireside_store.orm.base import Base
from fireside_store.orm.types import JsonOf


@dataclass(frozen=True, kw_only=True)
class ReminderData:
    """``reminders.data_json`` 的形状（索引列之外的提醒内容）。"""

    text: str = ""
    fact_ids: tuple[FactId, ...] = ()
    entity_ids: tuple[EntityId, ...] = ()
    annotation_id: AnnotationId | None = None

    @classmethod
    def of(cls, r: Reminder) -> Self:
        return cls(text=r.text, fact_ids=r.fact_ids, entity_ids=r.entity_ids, annotation_id=r.annotation_id)


class ReminderEntity(Base):
    __tablename__ = "reminders"
    __table_args__ = (
        CheckConstraint("timing IN ('pre','post')", name="timing"),
        CheckConstraint(
            "kind IN ('co_presence_relation','suspended_item','open_thread','related_history')", name="kind"
        ),
        CheckConstraint("status IN ('shown','dismissed','used')", name="status"),
        CheckConstraint("json_valid(data_json)", name="data_json"),
        Index("idx_reminders_act", "act_id", "timing"),
        Index("uq_reminders_dedup", "act_id", "dedup_key", unique=True),
    )

    id: Mapped[ReminderId] = mapped_column(primary_key=True)
    channel_id: Mapped[ChannelId]
    act_id: Mapped[ActId] = mapped_column(ForeignKey("acts.id"))
    timing: Mapped[ReminderTiming] = mapped_column(Text)
    kind: Mapped[ReminderKind] = mapped_column(Text)
    dedup_key: Mapped[str]
    status: Mapped[ReminderStatus] = mapped_column(Text)
    data: Mapped[ReminderData] = mapped_column("data_json", JsonOf(ReminderData))
    created_at: Mapped[datetime]

    def to_domain(self) -> Reminder:
        d = self.data
        return Reminder(
            id=self.id,
            channel_id=self.channel_id,
            act_id=self.act_id,
            timing=self.timing,
            kind=self.kind,
            text=d.text,
            fact_ids=d.fact_ids,
            entity_ids=d.entity_ids,
            annotation_id=d.annotation_id,
            status=self.status,
            created_at=self.created_at,
        )

    @classmethod
    def from_domain(cls, r: Reminder) -> Self:
        return cls(
            id=r.id,
            channel_id=r.channel_id,
            act_id=r.act_id,
            timing=r.timing,
            kind=r.kind,
            dedup_key=r.dedup_key,
            status=r.status,
            data=ReminderData.of(r),
            created_at=r.created_at,
        )


__all__ = ["ReminderData", "ReminderEntity"]
