"Construct agents from the current role template."

from __future__ import annotations

import logging

from fireside.agents.config import AgentsConfig
from fireside.agents.defaults import default_template
from fireside.agents.instance import AgentInstance
from fireside.agents.loop import AgentLoop, LoopAgent
from fireside.agents.loops import build_loop
from fireside.agents.sources import TemplateSource, TraceSink
from fireside.llm.gateway import Gateway
from fireside.models.agents import AgentRole, AgentTemplate, AgentTrace
from fireside.models.llm import CallContext, ModelSpec

logger = logging.getLogger(__name__)


class AgentHost:
    def __init__(
        self,
        gateway: Gateway,
        *,
        templates: TemplateSource | None = None,
        traces: TraceSink | None = None,
        config: AgentsConfig | None = None,
        loop: AgentLoop | None = None,
    ) -> None:
        self.gateway = gateway
        self.templates = templates
        self.traces = traces
        self.config = config or AgentsConfig()
        # Tests can supply a loop directly. Production chooses the role template or global default.
        self._loop_override = loop

    def loop_for(self, template: AgentTemplate) -> AgentLoop:
        "Select the configured loop and verify its dependencies."
        if self._loop_override is not None:
            return self._loop_override
        return build_loop(template.loop or self.config.loop, gateway=self.gateway, config=self.config)

    def context_model(self, template: AgentTemplate, purpose: str, ctx: CallContext) -> ModelSpec:
        "Resolve the same model used for inference when budgeting context."
        over = (
            ctx.model_copy(update={"model_override": template.model})
            if template.model and not ctx.model_override
            else ctx
        )
        return self.gateway.resolve_model(purpose, over)

    async def template(self, role: AgentRole) -> AgentTemplate:
        "Load the current role template or use the role default."
        if self.templates is not None:
            try:
                found = await self.templates.get(role)
            except Exception:  # noqa: BLE001 - a missing template uses the role default
                logger.warning("could not load agent template %s; using default", role, exc_info=True)
                found = None
            if found is not None:
                return found
        return default_template(role)

    async def agent(self, role: AgentRole) -> LoopAgent:
        """A long-lived agent for one conversation of the role, on the loop its current template selects."""
        return self.loop_for(await self.template(role)).agent()

    async def instance(self, role: AgentRole, purpose: str) -> AgentInstance:
        template = await self.template(role)
        return AgentInstance(
            role,
            purpose=purpose,
            template=template,
            gateway=self.gateway,
            loop=self.loop_for(template),
            traces=self.traces,
            config=self.config,
        )

    async def record(self, trace: AgentTrace) -> None:
        """Record a trace that no agent run produced, such as a decision model's; a sink failure never stops play."""
        if self.traces is None:
            return
        try:
            await self.traces.record(trace)
        except Exception:  # noqa: BLE001 - a logging failure must not interrupt play
            logger.warning("could not record agent trace %s", trace.id, exc_info=True)

    def utility(self, role: AgentRole, purpose: str) -> AgentInstance:
        """An instance on the role's default template, so the purpose's model slot applies.

        Small structured decisions use this to run on the cheap slot regardless of the role's configured model.
        """
        template = default_template(role)
        return AgentInstance(
            role,
            purpose=purpose,
            template=template,
            gateway=self.gateway,
            loop=self.loop_for(template),
            traces=self.traces,
            config=self.config,
        )


__all__ = ["AgentHost"]
