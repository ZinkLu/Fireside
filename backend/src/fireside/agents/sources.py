"Persistence interfaces for role templates and traces."

from __future__ import annotations

from typing import Protocol

from fireside.models.agents import AgentTemplate, AgentTrace


class TemplateSource(Protocol):
    "Source for the current role template."

    async def get(self, role: str) -> AgentTemplate | None: ...


class TraceSink(Protocol):
    "Persistence target for completed traces."

    async def record(self, trace: AgentTrace) -> None: ...


__all__ = [
    "TemplateSource",
    "TraceSink",
]
