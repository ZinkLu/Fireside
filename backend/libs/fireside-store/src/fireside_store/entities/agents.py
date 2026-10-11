"""agents 上下文的表：agent_profiles（结构与元数据）/ agent_traces（缓存与支撑，可清空）。"""

from datetime import datetime
from typing import Any, Self

from fireside_agents.model import AgentProfile, AgentRole, AgentTrace, MonologuePolicy, ToolCallRecord, TraceOutcome
from fireside_kernel.ids import ActId, AgentProfileId, AgentTraceId, ChannelId, RunId, SeatId
from sqlalchemy import CheckConstraint, ForeignKey, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from fireside_store.orm.base import Base
from fireside_store.orm.types import IntBool, JsonOf


class AgentProfileEntity(Base):
    __tablename__ = "agent_profiles"
    __table_args__ = (
        CheckConstraint(
            "role IN ('actor','director','narrator','summarizer','direction_assistant','driver')", name="role"
        ),
        CheckConstraint("json_valid(tools_json) AND json_type(tools_json) = 'array'", name="tools_json"),
        CheckConstraint("json_valid(monologue_json)", name="monologue_json"),
        CheckConstraint("max_tool_calls BETWEEN 0 AND 16", name="max_tool_calls"),
        CheckConstraint("version >= 1", name="version"),
        CheckConstraint("(role = 'actor') = (seat_id IS NOT NULL)", name="actor_has_seat"),
        Index("uq_agent_profiles_seat", "channel_id", "seat_id", unique=True, sqlite_where=text("seat_id IS NOT NULL")),
        Index("uq_agent_profiles_role", "channel_id", "role", unique=True, sqlite_where=text("seat_id IS NULL")),
    )

    id: Mapped[AgentProfileId] = mapped_column(primary_key=True)
    channel_id: Mapped[ChannelId] = mapped_column(ForeignKey("channels.id", ondelete="CASCADE"))
    role: Mapped[AgentRole] = mapped_column(Text)
    monologue: Mapped[MonologuePolicy] = mapped_column("monologue_json", JsonOf(MonologuePolicy))
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    seat_id: Mapped[SeatId | None] = mapped_column(ForeignKey("seats.id", ondelete="CASCADE"), default=None)
    worldview: Mapped[str] = mapped_column(default="", server_default=text("''"))
    style: Mapped[str] = mapped_column(default="", server_default=text("''"))
    instructions: Mapped[str] = mapped_column(default="", server_default=text("''"))
    tools: Mapped[tuple[str, ...]] = mapped_column(
        "tools_json", JsonOf(tuple[str, ...]), default=(), server_default=text("'[]'")
    )
    max_tool_calls: Mapped[int] = mapped_column(default=4, server_default=text("4"))
    version: Mapped[int] = mapped_column(default=1, server_default=text("1"))
    model: Mapped[str | None] = mapped_column(default=None)  # 0002：覆盖角色模板的模型
    key_act_model: Mapped[str | None] = mapped_column(default=None)

    def to_domain(self) -> AgentProfile:
        return AgentProfile(
            id=self.id,
            channel_id=self.channel_id,
            role=self.role,
            seat_id=self.seat_id,
            worldview=self.worldview,
            style=self.style,
            instructions=self.instructions,
            tools=tuple(self.tools),
            monologue=self.monologue,
            max_tool_calls=self.max_tool_calls,
            model=self.model,
            key_act_model=self.key_act_model,
            version=self.version,
            created_at=self.created_at,
            updated_at=self.updated_at,
            persisted=True,
        )

    @classmethod
    def from_domain(cls, p: AgentProfile) -> Self:
        if p.created_at is None or p.updated_at is None:
            raise ValueError(f"agent profile {p.id} needs created_at/updated_at before it is stored")
        return cls(
            id=p.id,
            channel_id=p.channel_id,
            role=p.role,
            monologue=p.monologue,
            created_at=p.created_at,
            updated_at=p.updated_at,
            seat_id=p.seat_id,
            worldview=p.worldview,
            style=p.style,
            instructions=p.instructions,
            tools=tuple(p.tools),
            max_tool_calls=p.max_tool_calls,
            version=p.version,
            model=p.model,
            key_act_model=p.key_act_model,
        )


class AgentTraceEntity(Base):
    __tablename__ = "agent_traces"
    __table_args__ = (
        CheckConstraint("outcome IN ('ok','failed','cancelled')", name="outcome"),
        CheckConstraint("dry_run IN (0, 1)", name="dry_run"),
        CheckConstraint("json_valid(tool_calls_json)", name="tool_calls_json"),
        CheckConstraint("json_valid(inner_monologues_json)", name="inner_monologues_json"),
        CheckConstraint("output_json IS NULL OR json_valid(output_json)", name="output_json"),
        CheckConstraint("messages_json IS NULL OR json_valid(messages_json)", name="messages_json"),
        Index("idx_agent_traces_channel", "channel_id", "started_at"),
        Index("idx_agent_traces_run", "run_id"),
        Index("idx_agent_traces_act", "act_id"),
    )

    id: Mapped[AgentTraceId] = mapped_column(primary_key=True)
    role: Mapped[AgentRole] = mapped_column(Text)
    purpose: Mapped[str]
    outcome: Mapped[TraceOutcome] = mapped_column(Text)
    started_at: Mapped[datetime]
    ended_at: Mapped[datetime]
    profile_id: Mapped[AgentProfileId | None] = mapped_column(default=None)
    profile_version: Mapped[int | None] = mapped_column(default=None)
    channel_id: Mapped[ChannelId | None] = mapped_column(default=None)
    seat_id: Mapped[SeatId | None] = mapped_column(default=None)
    run_id: Mapped[RunId | None] = mapped_column(default=None)
    act_id: Mapped[ActId | None] = mapped_column(default=None)
    dry_run: Mapped[bool] = mapped_column(IntBool(), default=False, server_default=text("0"))
    tool_calls: Mapped[tuple[ToolCallRecord, ...]] = mapped_column(
        "tool_calls_json", JsonOf(tuple[ToolCallRecord, ...]), default=(), server_default=text("'[]'")
    )
    inner_monologues: Mapped[tuple[str, ...]] = mapped_column(
        "inner_monologues_json", JsonOf(tuple[str, ...]), default=(), server_default=text("'[]'")
    )
    output: Mapped[dict[str, Any] | None] = mapped_column(  # TODO(typed): 各角色结构化输出（按 role / purpose 不同）
        "output_json", JsonOf(dict[str, Any]), default=None
    )
    # pydantic-ai ``ModelMessagesTypeAdapter`` 序列化后的原始 JSON 文本（领域层同样按文本持有，原样存取）
    messages: Mapped[str | None] = mapped_column("messages_json", Text, default=None)
    # 上下文构建记录（``TraceContext`` 序列化后的原始 JSON 文本，原样存取；None = 该调用未提供）
    context: Mapped[str | None] = mapped_column("context_json", Text, default=None)
    requests: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    tokens_in: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    tokens_out: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    cost_usd_micros: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    error: Mapped[str | None] = mapped_column(default=None)

    def to_domain(self) -> AgentTrace:
        return AgentTrace(
            id=self.id,
            role=self.role,
            purpose=self.purpose,
            outcome=self.outcome,
            started_at=self.started_at,
            ended_at=self.ended_at,
            profile_id=self.profile_id,
            profile_version=self.profile_version,
            channel_id=self.channel_id,
            seat_id=self.seat_id,
            run_id=self.run_id,
            act_id=self.act_id,
            dry_run=self.dry_run,
            tool_calls=tuple(self.tool_calls),
            inner_monologues=tuple(self.inner_monologues),
            output=self.output,
            messages_json=self.messages,
            context_json=self.context,
            requests=self.requests,
            tokens_in=self.tokens_in,
            tokens_out=self.tokens_out,
            cost_usd_micros=self.cost_usd_micros,
            error=self.error,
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
            profile_id=t.profile_id,
            profile_version=t.profile_version,
            channel_id=t.channel_id,
            seat_id=t.seat_id,
            run_id=t.run_id,
            act_id=t.act_id,
            dry_run=t.dry_run,
            tool_calls=tuple(t.tool_calls),
            inner_monologues=tuple(t.inner_monologues),
            output=t.output,
            messages=t.messages_json,
            context=t.context_json,
            requests=t.requests,
            tokens_in=t.tokens_in,
            tokens_out=t.tokens_out,
            cost_usd_micros=t.cost_usd_micros,
            error=t.error,
        )


__all__ = ["AgentProfileEntity", "AgentTraceEntity"]
