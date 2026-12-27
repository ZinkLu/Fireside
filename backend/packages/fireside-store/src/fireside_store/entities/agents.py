"""Diagnostic agent trace records."""

from datetime import datetime
from typing import Any, Self

from sqlalchemy import CheckConstraint, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from fireside_models.agents import AgentRole, AgentTrace, ToolCallRecord, TraceOutcome
from fireside_models.ids import AgentTraceId, GameId, SeatId
from fireside_store.orm.base import Base
from fireside_store.orm.types import IntBool, JsonOf


class AgentTraceEntity(Base):
    __tablename__ = "agent_traces"
    __table_args__ = (
        CheckConstraint("outcome IN ('ok','failed','cancelled')", name="outcome"),
        CheckConstraint("json_valid(tool_calls_json)", name="tool_calls_json"),
        CheckConstraint("output_json IS NULL OR json_valid(output_json)", name="output_json"),
        CheckConstraint("messages_json IS NULL OR json_valid(messages_json)", name="messages_json"),
        Index("idx_agent_traces_game", "game_id", "started_at"),
    )

    id: Mapped[AgentTraceId] = mapped_column(primary_key=True)
    role: Mapped[AgentRole] = mapped_column(Text)
    purpose: Mapped[str]
    outcome: Mapped[TraceOutcome] = mapped_column(Text)
    started_at: Mapped[datetime]
    ended_at: Mapped[datetime]
    game_id: Mapped[GameId | None] = mapped_column(default=None)
    seat_id: Mapped[SeatId | None] = mapped_column(default=None)
    tool_calls: Mapped[tuple[ToolCallRecord, ...]] = mapped_column(
        "tool_calls_json", JsonOf(tuple[ToolCallRecord, ...]), default=(), server_default=text("'[]'")
    )
    output: Mapped[dict[str, Any] | None] = mapped_column(  # Structured output varies by role.
        "output_json", JsonOf(dict[str, Any]), default=None
    )
    # Store pydantic-ai's serialized ModelMessagesTypeAdapter output verbatim.
    messages: Mapped[str | None] = mapped_column("messages_json", Text, default=None)
    requests: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    tokens_in: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    tokens_out: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    tokens_cache_read: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    cost_usd_micros: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    error: Mapped[str | None] = mapped_column(default=None)
    loop: Mapped[str | None] = mapped_column(Text, default=None)
    requested_model: Mapped[str | None] = mapped_column(Text, default=None)
    model: Mapped[str | None] = mapped_column(Text, default=None)
    cost_unknown: Mapped[bool] = mapped_column(IntBool(), default=False, server_default=text("0"))

    def to_domain(self) -> AgentTrace:
        return AgentTrace(
            id=self.id,
            role=self.role,
            purpose=self.purpose,
            outcome=self.outcome,
            started_at=self.started_at,
            ended_at=self.ended_at,
            game_id=self.game_id,
            seat_id=self.seat_id,
            tool_calls=tuple(self.tool_calls),
            output=self.output,
            messages_json=self.messages,
            requests=self.requests,
            tokens_in=self.tokens_in,
            tokens_out=self.tokens_out,
            tokens_cache_read=self.tokens_cache_read,
            cost_usd_micros=self.cost_usd_micros,
            error=self.error,
            loop=self.loop,
            requested_model=self.requested_model,
            model=self.model,
            cost_unknown=self.cost_unknown,
        )

    @classmethod
    def from_domain(cls, t: AgentTrace) -> Self:
        return cls(
            id=t.id,
            role=t.role,
            purpose=t.purpose,
            outcome=t.outcome,
            started_at=t.started_at,
            ended_at=t.ended_at,
            game_id=t.game_id,
            seat_id=t.seat_id,
            tool_calls=tuple(t.tool_calls),
            output=t.output,
            messages=t.messages_json,
            requests=t.requests,
            tokens_in=t.tokens_in,
            tokens_out=t.tokens_out,
            tokens_cache_read=t.tokens_cache_read,
            cost_usd_micros=t.cost_usd_micros,
            error=t.error,
            loop=t.loop,
            requested_model=t.requested_model,
            model=t.model,
            cost_unknown=t.cost_unknown,
        )


__all__ = ["AgentTraceEntity"]
