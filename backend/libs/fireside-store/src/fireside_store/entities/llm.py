"""llm 账本与嵌入缓存的表：llm_usage / embedding_cache（无外键：账本在被引用对象删除后仍保留）。"""

from datetime import datetime
from typing import Self

from fireside_kernel.ids import ActId, BranchId, ChannelId, RunId, SeatId, UsageId, WorldId
from fireside_llm.types import Modality, Outcome, UnitKind, UsageRecord
from sqlalchemy import CheckConstraint, Index, LargeBinary, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from fireside_store.orm.base import Base
from fireside_store.orm.types import IntBool


class LlmUsageEntity(Base):
    __tablename__ = "llm_usage"
    __table_args__ = (
        CheckConstraint("modality IN ('text','embedding','image','audio')", name="modality"),
        CheckConstraint("unit_kind IN ('tokens','image','second','character','request')", name="unit_kind"),
        CheckConstraint("outcome IN ('ok','repaired','failed','cancelled')", name="outcome"),
        Index("idx_usage_channel_ts", "channel_id", "ts"),
        Index("idx_usage_world_ts", "world_id", "ts"),
        Index("idx_usage_act", "act_id"),
        Index("idx_usage_run", "run_id"),
        Index("idx_usage_job", "job_id"),
        Index("idx_usage_purpose_ts", "purpose", "ts"),
    )

    id: Mapped[UsageId] = mapped_column(primary_key=True)
    ts: Mapped[datetime]
    purpose: Mapped[str]
    provider: Mapped[str]
    model: Mapped[str]
    outcome: Mapped[Outcome] = mapped_column(Text)
    modality: Mapped[Modality] = mapped_column(Text, default="text", server_default=text("'text'"))
    tokens_in: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    tokens_out: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    units: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    unit_kind: Mapped[UnitKind] = mapped_column(Text, default="tokens", server_default=text("'tokens'"))
    cost_usd_micros: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    cost_unknown: Mapped[bool] = mapped_column(IntBool(), default=False, server_default=text("0"))
    latency_ms: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    world_id: Mapped[WorldId | None] = mapped_column(default=None)
    channel_id: Mapped[ChannelId | None] = mapped_column(default=None)
    branch_id: Mapped[BranchId | None] = mapped_column(default=None)
    act_id: Mapped[ActId | None] = mapped_column(default=None)
    run_id: Mapped[RunId | None] = mapped_column(default=None)
    seat_id: Mapped[SeatId | None] = mapped_column(default=None)
    job_id: Mapped[str | None] = mapped_column(default=None)
    trace_id: Mapped[str | None] = mapped_column(default=None)

    def to_domain(self) -> UsageRecord:
        return UsageRecord(
            id=self.id,
            ts=self.ts,
            purpose=self.purpose,
            provider=self.provider,
            model=self.model,
            outcome=self.outcome,
            modality=self.modality,
            tokens_in=self.tokens_in,
            tokens_out=self.tokens_out,
            units=self.units,
            unit_kind=self.unit_kind,
            cost_usd_micros=self.cost_usd_micros,
            cost_unknown=self.cost_unknown,
            latency_ms=self.latency_ms,
            world_id=self.world_id,
            channel_id=self.channel_id,
            branch_id=self.branch_id,
            act_id=self.act_id,
            run_id=self.run_id,
            seat_id=self.seat_id,
            job_id=self.job_id,
            trace_id=self.trace_id,
        )

    @classmethod
    def from_domain(cls, r: UsageRecord) -> Self:
        return cls(
            id=r.id,
            ts=r.ts,
            purpose=str(r.purpose),
            provider=r.provider,
            model=r.model,
            outcome=r.outcome,
            modality=r.modality,
            tokens_in=r.tokens_in,
            tokens_out=r.tokens_out,
            units=r.units,
            unit_kind=r.unit_kind,
            cost_usd_micros=r.cost_usd_micros,
            cost_unknown=r.cost_unknown,
            latency_ms=r.latency_ms,
            world_id=r.world_id,
            channel_id=r.channel_id,
            branch_id=r.branch_id,
            act_id=r.act_id,
            run_id=r.run_id,
            seat_id=r.seat_id,
            job_id=r.job_id,
            trace_id=r.trace_id,
        )


class EmbeddingCacheEntity(Base):
    __tablename__ = "embedding_cache"

    text_hash: Mapped[str] = mapped_column(primary_key=True)
    model: Mapped[str] = mapped_column(primary_key=True)
    dim: Mapped[int]
    vector: Mapped[bytes] = mapped_column(LargeBinary)  # float32 小端打包（见 repos/llm.py pack_vector）
    created_at: Mapped[datetime]


__all__ = ["EmbeddingCacheEntity", "LlmUsageEntity"]
