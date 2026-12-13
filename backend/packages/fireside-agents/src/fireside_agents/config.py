"""Agent runtime and YAML-backed role configuration."""

from __future__ import annotations

from typing import Annotated, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator

from fireside_models.agents import AgentRole, AgentTemplate, HarnessSettings, LoopName


class AgentRoleConfig(BaseModel):
    """One role template; Harness options are scalar fields beside model and prompt."""

    model_config = ConfigDict(extra="forbid")

    model: str | None = None
    system_prompt: str = Field("", max_length=8000)
    loop: LoopName | None = None
    spill: bool = True
    spill_over_chars: int = Field(8_000, ge=500, le=200_000)
    spill_preview_chars: int = Field(1_000, ge=100, le=20_000)
    compact: bool = True
    compact_target_fraction: float = Field(0.70, gt=0.1, lt=1.0)
    compact_trigger_tokens: int | None = Field(120_000, ge=1_000, le=10_000_000)
    compact_keep_tool_pairs: int = Field(3, ge=0, le=50)
    compact_keep_messages: int = Field(8, ge=2, le=100)

    def template(self, role: AgentRole) -> AgentTemplate:
        harness = HarnessSettings.model_validate(self.model_dump(include=set(HarnessSettings.model_fields)))
        return AgentTemplate(
            role=role,
            model=self.model,
            system_prompt=self.system_prompt,
            loop=self.loop,
            harness=harness,
        )


class AgentsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    loop: Annotated[
        LoopName,
        Field(description="The default tool loop used when a role template does not specify one."),
    ] = "pydantic_ai"
    roles: dict[AgentRole, AgentRoleConfig] = Field(default_factory=dict)

    @field_validator("loop", mode="before")
    @classmethod
    def _known_loop(cls, v: object) -> object:
        if isinstance(v, str) and v not in get_args(LoopName):
            raise ValueError(f"Unknown agent loop {v!r}. Available loops: {get_args(LoopName)}.")
        return v

    @field_validator("roles")
    @classmethod
    def _known_role_loops(cls, roles: dict[AgentRole, AgentRoleConfig]) -> dict[AgentRole, AgentRoleConfig]:
        for role, config in roles.items():
            if config.loop is not None and config.loop not in get_args(LoopName):
                raise ValueError(f"agents.roles.{role}.loop: unknown agent loop {config.loop!r}")
        return roles

    keep_messages: bool = Field(True, description="Store full request and response messages in agent traces")
    keep_thinking: bool = Field(True, description="Include reasoning in owner-only agent traces")
    trace_retention_days: int = Field(30, ge=1, description="Trace retention in days")
    tool_result_preview_chars: int = Field(200, ge=20, description="Maximum length of tool-result previews in traces")
