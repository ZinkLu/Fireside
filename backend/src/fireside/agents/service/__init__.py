"""Agent template and trace services. Importing this package registers them with the container."""

from fireside.agents.service.templates import AgentTemplateService, RepoTemplateSource
from fireside.agents.service.traces import AgentTraceService, RepoTraceSink

__all__ = ["AgentTemplateService", "AgentTraceService", "RepoTemplateSource", "RepoTraceSink"]
