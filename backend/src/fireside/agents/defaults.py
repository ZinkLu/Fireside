"""Default agent templates."""

from __future__ import annotations

from fireside_models.agents import AgentRole, AgentTemplate


def default_template(role: AgentRole) -> AgentTemplate:
    return AgentTemplate(role=role)
