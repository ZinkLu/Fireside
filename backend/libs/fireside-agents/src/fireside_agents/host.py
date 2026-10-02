"""``AgentHost``（20-agents.md §3）：按持久化档案现场构造实例。宿主本身无可变状态（INV-2）。"""

from __future__ import annotations

import logging
from typing import Any

from fireside_llm import CallContext

from fireside_agents.config import AgentsConfig
from fireside_agents.model import AgentProfile, AgentRole, default_profile
from fireside_agents.monologue import InnerVoice
from fireside_agents.ports import ProfileSource, TraceSink
from fireside_agents.roles import (
    ActorInstance,
    DirectionAssistantInstance,
    DirectorInstance,
    DriverInstance,
    NarratorInstance,
    SummarizerInstance,
)
from fireside_agents.tools import TurnDeps

logger = logging.getLogger(__name__)


class AgentHost:
    def __init__(
        self,
        gateway: Any,
        *,
        profiles: ProfileSource | None = None,
        traces: TraceSink | None = None,
        config: AgentsConfig | None = None,
    ) -> None:
        self.gateway = gateway
        self.profiles = profiles
        self.traces = traces
        self.config = config or AgentsConfig()
        self.inner_voice = InnerVoice(gateway, self.config)

    # ------------------------------------------------------------ 档案
    def profile(self, channel_id: str, role: AgentRole, seat_id: str | None = None) -> AgentProfile:
        found = None
        if self.profiles is not None and channel_id:
            try:
                found = self.profiles.get(channel_id, role, seat_id)
            except Exception:  # noqa: BLE001 - 读不到档案时用缺省档案，推演不中断
                logger.warning(
                    "could not load agent profile %s/%s/%s; using default", channel_id, role, seat_id, exc_info=True
                )
        return found or default_profile(channel_id, role, seat_id)

    def _kw(self) -> dict[str, Any]:
        return {"gateway": self.gateway, "traces": self.traces, "config": self.config}

    # ------------------------------------------------------------ 实例
    def actor(self, channel_id: str, seat_id: str) -> ActorInstance:
        return ActorInstance(self.profile(channel_id, "actor", seat_id), inner_voice=self.inner_voice, **self._kw())

    def director(self, channel_id: str) -> DirectorInstance:
        return DirectorInstance(self.profile(channel_id, "director"), **self._kw())

    def narrator(self, channel_id: str) -> NarratorInstance:
        return NarratorInstance(self.profile(channel_id, "narrator"), **self._kw())

    def summarizer(self, channel_id: str) -> SummarizerInstance:
        return SummarizerInstance(self.profile(channel_id, "summarizer"), **self._kw())

    def direction_assistant(self, channel_id: str) -> DirectionAssistantInstance:
        return DirectionAssistantInstance(self.profile(channel_id, "direction_assistant"), **self._kw())

    def driver(self, channel_id: str) -> DriverInstance:
        return DriverInstance(self.profile(channel_id, "driver"), **self._kw())

    # ------------------------------------------------------------ 依赖
    def deps(self, instance: Any, ctx: CallContext, *, author_lens: Any = None, seat_lens: Any = None) -> TurnDeps:
        return TurnDeps(
            profile=instance.profile,
            ctx=ctx,
            config=self.config,
            author_lens=author_lens,
            seat_lens=seat_lens,
            inner_voice=self.inner_voice,
        )


__all__ = ["AgentHost"]
