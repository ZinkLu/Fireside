"Role templates, harness preferences and trace records."

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Final, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field

from fireside.models.base import FrozenModel
from fireside.models.ids import AgentTraceId, GameId, SeatId

logger = logging.getLogger(__name__)

AgentRole = Literal["gm", "player", "npc", "authoring_assistant"]
ROLES: Final[tuple[str, ...]] = get_args(AgentRole)
TraceOutcome = Literal["ok", "failed", "cancelled"]

# Loop identifiers are checked against the implementation registry on import.
LoopName = Literal["pydantic_ai"]


class HarnessSettings(BaseModel):
    "Spill and compaction preferences for a role."

    model_config = ConfigDict(frozen=True, extra="forbid")

    spill: bool = Field(True, description="Store long tool results and retain a preview for retrieval")
    spill_over_chars: int = Field(
        8_000, ge=500, le=200_000, description="Maximum tool result length before storing it separately"
    )
    spill_preview_chars: int = Field(1_000, ge=100, le=20_000, description="Length of a stored tool result preview")
    compact: bool = Field(True, description="Compact the history in the background as it approaches the context window")
    compact_target_fraction: float = Field(
        0.70, gt=0.1, lt=1.0, description="Fraction of the model context window that triggers compaction"
    )
    compact_trigger_tokens: int | None = Field(
        None,
        ge=1_000,
        le=10_000_000,
        description="Absolute history size in tokens that also triggers compaction; the lower threshold wins",
    )
    compact_keep_tool_pairs: int = Field(3, ge=0, le=50, description="Recent tool calls to keep during compaction")
    compact_keep_messages: int = Field(
        8, ge=2, le=100, description="Recent messages to preserve verbatim during summarization"
    )

    def compact_threshold(self, context_window: int) -> int:
        """History size that starts background compaction: whichever of the two gates fires first."""
        by_fraction = int(context_window * self.compact_target_fraction)
        if self.compact_trigger_tokens is None:
            return by_fraction
        return min(by_fraction, self.compact_trigger_tokens)


class AgentTemplate(BaseModel):
    "User-configured defaults for an agent role."

    model_config = ConfigDict(frozen=True, extra="forbid")

    role: AgentRole
    model: str | None = Field(None, description="Model for this role, or the default model")
    system_prompt: str = Field("", max_length=8000, description="Author instructions appended to the base prompt")
    loop: LoopName | None = Field(None, description="Tool loop for this role, or the global agents.loop")
    harness: HarnessSettings = Field(default_factory=HarnessSettings)
    version: int = 1
    updated_at: datetime | None = None

    @property
    def settings_key(self) -> str:
        return template_key(self.role)

    def instructions(self, base: str) -> str:
        "Append the author's instructions to the base instructions."
        extra = self.system_prompt.strip()
        return f"{base.strip()}\n\n{extra}" if extra else base.strip()


class ToolCallRecord(FrozenModel):
    name: str
    args: dict[str, Any] = Field(default_factory=dict)
    result_preview: str = ""
    result_chars: int = 0
    ms: int = 0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "args": self.args,
            "result_preview": self.result_preview,
            "result_chars": self.result_chars,
            "ms": self.ms,
            "error": self.error,
        }


class AgentTrace(FrozenModel):
    "Owner-visible diagnostic record of one completed or failed run."

    id: AgentTraceId
    role: AgentRole
    purpose: str
    outcome: TraceOutcome
    started_at: datetime
    ended_at: datetime
    game_id: GameId | None = None
    seat_id: SeatId | None = None
    tool_calls: tuple[ToolCallRecord, ...] = ()
    output: dict[str, Any] | None = None
    messages_json: str | None = None
    requests: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd_micros: int = 0
    error: str | None = None
    # Selected loop, requested model and reported model.
    loop: str | None = None
    requested_model: str | None = None
    model: str | None = None
    cost_unknown: bool = False


LoopAuth = Literal["gateway", "api_key", "login"]


class LoopStatus(FrozenModel):
    "Availability of an agent engine."

    installed: bool
    ready: bool | None  # None means availability could not be determined.
    auth: LoopAuth | None = None
    detail: str = ""


class LoopInfo(FrozenModel):
    "Metadata for a registered engine."

    name: str
    title: str
    description: str
    module: str


#: Workspace setting that selects the global agent loop.
AGENT_LOOP_KEY: Final = "agent_loop"


class AgentLoopSetting(BaseModel):
    """Global agent loop setting."""

    model_config = ConfigDict(extra="forbid")
    loop: LoopName


def template_key(role: str) -> str:
    return f"agent_template:{role}"


__all__ = [
    "AGENT_LOOP_KEY",
    "ROLES",
    "AgentLoopSetting",
    "AgentRole",
    "AgentTemplate",
    "AgentTrace",
    "HarnessSettings",
    "LoopName",
    "ToolCallRecord",
    "TraceOutcome",
    "LoopAuth",
    "LoopStatus",
    "LoopInfo",
    "template_key",
]
