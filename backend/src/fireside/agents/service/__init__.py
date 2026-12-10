"""Agent trace services. Importing this package registers them with the container."""

from fireside.agents.service.traces import AgentTraceService, RepoTraceSink

__all__ = ["AgentTraceService", "RepoTraceSink"]
