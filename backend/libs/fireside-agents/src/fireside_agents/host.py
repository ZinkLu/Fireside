"""``AgentHost``（20-agents.md §3）：按持久化档案现场构造实例。宿主本身无可变状态（INV-2）。

构造实例要先读档案（``ProfileSource`` 是 async），所以 ``await host.actor(channel_id, seat_id)`` 等都是协程。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path

from fireside_kernel.ids import ChannelId, SeatId
from fireside_llm import CallContext, Gateway

from fireside_agents.config import AgentsConfig
from fireside_agents.harness import BUILTIN_SKILLS
from fireside_agents.instance import AgentInstance
from fireside_agents.loop import AgentLoop
from fireside_agents.loops import build_loop
from fireside_agents.model import (
    AgentProfile,
    AgentRole,
    AgentTemplate,
    EffectiveAgent,
    default_profile,
    default_template,
)
from fireside_agents.monologue import InnerVoice
from fireside_agents.ports import AuthorLens, ProfileSource, SeatLens, TemplateSource, TraceSink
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
        gateway: Gateway,
        *,
        profiles: ProfileSource | None = None,
        templates: TemplateSource | None = None,
        traces: TraceSink | None = None,
        config: AgentsConfig | None = None,
        skill_roots: Sequence[Path] = (BUILTIN_SKILLS,),
        loop: AgentLoop | None = None,
    ) -> None:
        self.gateway = gateway
        self.profiles = profiles
        self.templates = templates
        self.skill_roots = tuple(skill_roots)
        self.traces = traces
        self.config = config or AgentsConfig()
        self.inner_voice = InnerVoice(gateway, self.config)
        # harness 是第二公民：``loop`` 参数整个替换（测试用）；否则按「模板 loop → 全局 agents.loop」逐实例解析
        self._loop_override = loop

    def loop_for(self, template: AgentTemplate) -> AgentLoop:
        """这个角色模板用的 harness：模板 loop → 全局缺省。未知名字 / 缺可选依赖在这里拒绝。"""
        if self._loop_override is not None:
            return self._loop_override
        return build_loop(
            template.loop or self.config.loop,
            gateway=self.gateway,
            config=self.config,
            skill_roots=self.skill_roots,
        )

    # ------------------------------------------------------------ 档案
    async def profile(self, channel_id: ChannelId, role: AgentRole, seat_id: SeatId | None = None) -> AgentProfile:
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

    async def template(self, role: AgentRole) -> AgentTemplate:
        """角色模板（设置页编辑）；读不到或没存过 → 内置缺省。"""
        if self.templates is not None:
            try:
                found = await self.templates.get(role)
            except Exception:  # noqa: BLE001 - 读不到模板时用缺省，推演不中断
                logger.warning("could not load agent template %s; using default", role, exc_info=True)
                found = None
            if found is not None:
                return found
        return default_template(role)

    async def effective(self, channel_id: ChannelId, role: AgentRole, seat_id: SeatId | None = None) -> EffectiveAgent:
        """模板 ⊕ 档案（报价、试调用与界面展示也用它）。"""
        return EffectiveAgent(await self.template(role), await self.profile(channel_id, role, seat_id))

    async def _build[I: AgentInstance](
        self, cls: type[I], channel_id: ChannelId, role: AgentRole, seat_id: SeatId | None = None
    ) -> I:
        eff = await self.effective(channel_id, role, seat_id)
        return cls(
            eff.profile,
            template=eff.template,
            gateway=self.gateway,
            loop=self.loop_for(eff.template),
            traces=self.traces,
            config=self.config,
        )

    # ------------------------------------------------------------ 实例
    async def actor(self, channel_id: ChannelId, seat_id: SeatId) -> ActorInstance:
        eff = await self.effective(channel_id, "actor", seat_id)
        return ActorInstance(
            eff.profile,
            template=eff.template,
            gateway=self.gateway,
            loop=self.loop_for(eff.template),
            traces=self.traces,
            config=self.config,
            inner_voice=self.inner_voice,
        )

    async def director(self, channel_id: ChannelId) -> DirectorInstance:
        return await self._build(DirectorInstance, channel_id, "director")

    async def narrator(self, channel_id: ChannelId) -> NarratorInstance:
        return await self._build(NarratorInstance, channel_id, "narrator")

    async def summarizer(self, channel_id: ChannelId) -> SummarizerInstance:
        return await self._build(SummarizerInstance, channel_id, "summarizer")

    async def direction_assistant(self, channel_id: ChannelId) -> DirectionAssistantInstance:
        return await self._build(DirectionAssistantInstance, channel_id, "direction_assistant")

    async def driver(self, channel_id: ChannelId) -> DriverInstance:
        return await self._build(DriverInstance, channel_id, "driver")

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
