"""Resolve role templates directly from validated YAML configuration."""

from __future__ import annotations

from typing import cast

from fireside.agents.config import AgentsConfig
from fireside.models.agents import AgentRole, AgentTemplate


class ConfigTemplateSource:
    """The read-only role-template source used by AgentHost."""

    def __init__(self, config: AgentsConfig) -> None:
        self.config = config

    async def get(self, role: str) -> AgentTemplate | None:
        typed_role = cast("AgentRole", role)  # AgentHost supplies a declared AgentRole.
        configured = self.config.roles.get(typed_role)
        return configured.template(typed_role) if configured is not None else None


__all__ = ["ConfigTemplateSource"]
