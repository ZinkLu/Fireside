"""Metered model calls and usage accounting."""

from datetime import datetime
from typing import Self

from sqlalchemy import CheckConstraint, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from fireside_models.ids import GameId, SeatId, UsageId, WorldId
from fireside_models.llm import Outcome, UsageRecord
from fireside_store.orm.base import Base
from fireside_store.orm.types import IntBool


class LlmUsageEntity(Base):
    __tablename__ = "llm_usage"
    __table_args__ = (
        CheckConstraint("outcome IN ('ok','repaired','failed','cancelled')", name="outcome"),
        Index("idx_usage_game_ts", "game_id", "ts"),
        Index("idx_usage_world_ts", "world_id", "ts"),
        Index("idx_usage_job", "job_id"),
        Index("idx_usage_purpose_ts", "purpose", "ts"),
    )

    id: Mapped[UsageId] = mapped_column(primary_key=True)
    ts: Mapped[datetime]
    purpose: Mapped[str]
    provider: Mapped[str]
    model: Mapped[str]
    outcome: Mapped[Outcome] = mapped_column(Text)
    tokens_in: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    tokens_out: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    tokens_cache_read: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    cost_usd_micros: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    cost_unknown: Mapped[bool] = mapped_column(IntBool(), default=False, server_default=text("0"))
    latency_ms: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    world_id: Mapped[WorldId | None] = mapped_column(default=None)
    game_id: Mapped[GameId | None] = mapped_column(default=None)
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
            tokens_in=self.tokens_in,
            tokens_out=self.tokens_out,
            tokens_cache_read=self.tokens_cache_read,
            cost_usd_micros=self.cost_usd_micros,
            cost_unknown=self.cost_unknown,
            latency_ms=self.latency_ms,
            world_id=self.world_id,
            game_id=self.game_id,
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
            tokens_in=r.tokens_in,
            tokens_out=r.tokens_out,
            tokens_cache_read=r.tokens_cache_read,
            cost_usd_micros=r.cost_usd_micros,
            cost_unknown=r.cost_unknown,
            latency_ms=r.latency_ms,
            world_id=r.world_id,
            game_id=r.game_id,
            seat_id=r.seat_id,
            job_id=r.job_id,
            trace_id=r.trace_id,
        )


__all__ = ["LlmUsageEntity"]
