"""``AgentHost``（20-agents.md §3）：按持久化档案现场构造实例。宿主本身无可变状态（INV-2）。

构造实例要先读档案（``ProfileSource`` 是 async），所以 ``await host.actor(channel_id, seat_id)`` 等都是协程。
"""

from __future__ import annotations

import logging
from typing import Any

from fireside_llm import CallContext

from fireside_agents.config import AgentsConfig
from fireside_agents.instance import AgentInstance
from fireside_agents.model import AgentProfile, AgentRole, default_profile
from fireside_agents.monologue import InnerVoice
from fireside_agents.ports import AuthorLens, ProfileSource, SeatLens, TraceSink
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
    async def profile(self, channel_id: str, role: AgentRole, seat_id: str | None = None) -> AgentProfile:
        found = None
        if self.profiles is not None and channel_id:
            try:
                found = await self.profiles.get(channel_id, role, seat_id)
            except Exception:  # noqa: BLE001 - 读不到档案时用缺省档案，推演不中断
                logger.warning(
                    "could not load agent profile %s/%s/%s; using default", channel_id, role, seat_id, exc_info=True
                )
        if found is None:
            logger.debug("no stored agent profile %s/%s/%s; using default", channel_id, role, seat_id)
            return default_profile(channel_id, role, seat_id)
        return found

    def _kw(self) -> dict[str, Any]:
        return {"gateway": self.gateway, "traces": self.traces, "config": self.config}

    # ------------------------------------------------------------ 实例
    async def actor(self, channel_id: str, seat_id: str) -> ActorInstance:
        return ActorInstance(
            await self.profile(channel_id, "actor", seat_id), inner_voice=self.inner_voice, **self._kw()
        )

    async def director(self, channel_id: str) -> DirectorInstance:
        return DirectorInstance(await self.profile(channel_id, "director"), **self._kw())

    async def narrator(self, channel_id: str) -> NarratorInstance:
        return NarratorInstance(await self.profile(channel_id, "narrator"), **self._kw())

    async def summarizer(self, channel_id: str) -> SummarizerInstance:
        return SummarizerInstance(await self.profile(channel_id, "summarizer"), **self._kw())

    async def direction_assistant(self, channel_id: str) -> DirectionAssistantInstance:
        return DirectionAssistantInstance(await self.profile(channel_id, "direction_assistant"), **self._kw())

    async def driver(self, channel_id: str) -> DriverInstance:
        return DriverInstance(await self.profile(channel_id, "driver"), **self._kw())

    # ------------------------------------------------------------ 依赖
    def deps(
        self,
        instance: AgentInstance,
        ctx: CallContext,
        *,
        author_lens: AuthorLens | None = None,
        seat_lens: SeatLens | None = None,
    ) -> TurnDeps:
        return TurnDeps(
            profile=instance.profile,
            ctx=ctx,
            config=self.config,
            author_lens=author_lens,
            seat_lens=seat_lens,
            inner_voice=self.inner_voice,
        )


__all__ = ["AgentHost"]
