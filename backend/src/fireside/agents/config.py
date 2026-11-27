"Agent runtime configuration."

from __future__ import annotations

from typing import Annotated, get_args

from pydantic import BaseModel, Field, field_validator

from fireside_models.agents import LoopName


class AgentsConfig(BaseModel):
    loop: Annotated[
        LoopName,
        Field(description="The default tool loop used when a role template does not specify one."),
    ] = "pydantic_ai"

    @field_validator("loop", mode="before")
    @classmethod
    def _known_loop(cls, v: object) -> object:
        "Reject an unknown loop at startup."
        if isinstance(v, str) and v not in get_args(LoopName):
            raise ValueError(f"Unknown agent loop {v!r}. Available loops: {get_args(LoopName)}.")
        return v

    keep_messages: bool = Field(True, description="Store full request and response messages in agent traces")
    keep_thinking: bool = Field(True, description="Include reasoning in owner-only agent traces")
    trace_retention_days: int = Field(30, ge=1, description="Trace retention in days")
    tool_result_preview_chars: int = Field(200, ge=20, description="Maximum length of tool-result previews in traces")
    tool_timeout_s: float = Field(300.0, gt=0, description="Maximum time for a tool call in seconds")
