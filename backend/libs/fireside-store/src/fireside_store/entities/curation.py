"""curation 上下文的表：fact_candidates / conflicts / annotations（索引列 + data_json）。"""

from datetime import datetime
from typing import Self

from fireside_curation.domain.annotation import Annotation, AnnotationKind, AnnotationStatus
from fireside_curation.domain.candidate import CandidateStatus, FactCandidate
from fireside_curation.domain.conflict import Conflict, ConflictKind, ConflictStatus
from fireside_kernel.ids import ActId, AnnotationId, CandidateId, ChannelId, ConflictId, FactId, TerminationId
from sqlalchemy import CheckConstraint, ForeignKey, Index, Text
from sqlalchemy.orm import Mapped, mapped_column

from fireside_store.orm.base import Base
from fireside_store.orm.types import JsonOf


class FactCandidateEntity(Base):
    __tablename__ = "fact_candidates"
    __table_args__ = (
        CheckConstraint("status IN ('pending','adopted','discarded','conflicted')", name="status"),
        CheckConstraint("json_valid(data_json)", name="data_json"),
        Index("idx_candidates_act", "act_id", "status"),
        Index("idx_candidates_materialize", "materialize_in_act_id"),
    )

    id: Mapped[CandidateId] = mapped_column(primary_key=True)
    act_id: Mapped[ActId] = mapped_column(ForeignKey("acts.id"))
    channel_id: Mapped[ChannelId]
    status: Mapped[CandidateStatus] = mapped_column(Text)
    data: Mapped[FactCandidate] = mapped_column("data_json", JsonOf(FactCandidate))
    created_at: Mapped[datetime]
    materialize_in_act_id: Mapped[ActId | None] = mapped_column(default=None)
    materialized_fact_id: Mapped[FactId | None] = mapped_column(default=None)
    decided_at: Mapped[datetime | None] = mapped_column(default=None)

    def to_domain(self) -> FactCandidate:
        return self.data

    @classmethod
    def from_domain(cls, c: FactCandidate) -> Self:
        return cls(
            id=c.id,
            act_id=c.act_id,
            channel_id=c.channel_id,
            status=c.status,
            data=c,
            created_at=c.created_at,
            materialize_in_act_id=c.materialize_in_act_id,
            materialized_fact_id=c.materialized_fact_id,
            decided_at=c.decided_at,
        )


class ConflictEntity(Base):
    __tablename__ = "conflicts"
    __table_args__ = (
        CheckConstraint("kind IN ('structural','semantic')", name="kind"),
        CheckConstraint("status IN ('open','resolved')", name="status"),
        CheckConstraint("json_valid(data_json)", name="data_json"),
        Index("idx_conflicts_channel", "channel_id", "status"),
        Index("idx_conflicts_candidate", "candidate_id"),
    )

    id: Mapped[ConflictId] = mapped_column(primary_key=True)
    channel_id: Mapped[ChannelId]
    act_id: Mapped[ActId] = mapped_column(ForeignKey("acts.id"))
    candidate_id: Mapped[CandidateId] = mapped_column(ForeignKey("fact_candidates.id", ondelete="CASCADE"))
    existing_fact_id: Mapped[FactId]
    kind: Mapped[ConflictKind] = mapped_column(Text)
    status: Mapped[ConflictStatus] = mapped_column(Text)
    data: Mapped[Conflict] = mapped_column("data_json", JsonOf(Conflict))
    created_at: Mapped[datetime]
    materialize_in_act_id: Mapped[ActId | None] = mapped_column(default=None)
    materialized_termination_id: Mapped[TerminationId | None] = mapped_column(default=None)
    resolved_at: Mapped[datetime | None] = mapped_column(default=None)

    def to_domain(self) -> Conflict:
        return self.data

    @classmethod
    def from_domain(cls, k: Conflict) -> Self:
        return cls(
            id=k.id,
            channel_id=k.channel_id,
            act_id=k.act_id,
            candidate_id=k.candidate_id,
            existing_fact_id=k.existing_fact_id,
            kind=k.kind,
            status=k.status,
            data=k,
            created_at=k.created_at,
            materialize_in_act_id=k.materialize_in_act_id,
            materialized_termination_id=k.materialized_termination_id,
            resolved_at=k.resolution.resolved_at if k.resolution else None,
        )


class AnnotationEntity(Base):
    __tablename__ = "annotations"
    __table_args__ = (
        CheckConstraint("kind IN ('thread','note')", name="kind"),
        CheckConstraint("status IN ('open','resolved')", name="status"),
        CheckConstraint("json_valid(data_json)", name="data_json"),
        Index("idx_annotations_channel", "channel_id", "status"),
    )

    id: Mapped[AnnotationId] = mapped_column(primary_key=True)
    channel_id: Mapped[ChannelId]
    act_id: Mapped[ActId] = mapped_column(ForeignKey("acts.id"))
    kind: Mapped[AnnotationKind] = mapped_column(Text)
    status: Mapped[AnnotationStatus] = mapped_column(Text)
    data: Mapped[Annotation] = mapped_column("data_json", JsonOf(Annotation))
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]

    def to_domain(self) -> Annotation:
        return self.data

    @classmethod
    def from_domain(cls, a: Annotation) -> Self:
        return cls(
            id=a.id,
            channel_id=a.channel_id,
            act_id=a.act_id,
            kind=a.kind,
            status=a.status,
            data=a,
            created_at=a.created_at,
            updated_at=a.updated_at,
        )


__all__ = ["AnnotationEntity", "ConflictEntity", "FactCandidateEntity"]
