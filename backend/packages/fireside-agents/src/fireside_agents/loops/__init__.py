"Registry of agent loop implementations."

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import get_args

from fireside_kernel.errors import ValidationError

from fireside_agents.compaction import WindowStore
from fireside_agents.config import AgentsConfig
from fireside_agents.loop import AgentLoop
from fireside_llm.gateway import Gateway
from fireside_models.agents import AgentTrace, LoopInfo, LoopName, LoopStatus

logger = logging.getLogger(__name__)


# Metadata for the installed loop implementations.
KNOWN_LOOPS: Mapping[str, LoopInfo] = {
    "pydantic_ai": LoopInfo(
        name="pydantic_ai",
        title="pydantic-ai (built in)",
        description="Metered model calls with tool-result storage and automatic compaction.",
        module="fireside_agents.loops.pydantic_ai",
    ),
}

type _Record = Callable[[AgentTrace], Awaitable[None]]
type _Maker = Callable[[Gateway, AgentsConfig, WindowStore | None, _Record | None], AgentLoop]


# Keep implementation imports lazy.
def _make_pydantic_ai(
    gateway: Gateway, config: AgentsConfig, windows: WindowStore | None, record: _Record | None
) -> AgentLoop:
    from fireside_agents.loops.pydantic_ai import PydanticAiLoop

    return PydanticAiLoop(gateway, config=config, windows=windows, record=record)


_MAKERS: Mapping[str, _Maker] = {
    "pydantic_ai": _make_pydantic_ai,
}


def loop_available(name: str) -> bool:
    "Check whether the runtime dependency is installed."
    return name in KNOWN_LOOPS


def missing_requirement(name: str) -> str | None:
    "Describe any missing runtime requirement."
    return None if name in KNOWN_LOOPS else f"Unknown agent loop: {name}"


async def probe_loop(name: str, gateway: Gateway) -> LoopStatus:
    "Determine whether this engine can run with the current gateway."
    if name not in KNOWN_LOOPS:
        raise ValidationError("Unknown agent loop", {"loop": name, "allowed": sorted(KNOWN_LOOPS)})
    router = gateway.router
    model = router.policy.force_model or router.effective_defaults().default
    if model:
        return LoopStatus(installed=True, ready=True, auth="gateway", detail=f"Using text provider {model}.")
    return LoopStatus(
        installed=True, ready=False, auth="gateway", detail="Configure an API key or add a local text provider."
    )


def build_loop(
    name: str,
    *,
    gateway: Gateway,
    config: AgentsConfig | None = None,
    windows: WindowStore | None = None,
    record: _Record | None = None,
) -> AgentLoop:
    "Construct the registered implementation."
    if name not in KNOWN_LOOPS:
        raise ValidationError("Unknown agent loop", {"loop": name, "allowed": sorted(KNOWN_LOOPS)})
    loop = _MAKERS[name](gateway, config or AgentsConfig(), windows, record)
    logger.debug("agent loop constructed: %s", loop.name)
    return loop


if not set(get_args(LoopName)) == set(KNOWN_LOOPS) == set(_MAKERS):  # pragma: no cover - checked at import
    raise RuntimeError("Loop registry disagrees with LoopName")


__all__ = [
    "KNOWN_LOOPS",
    "build_loop",
    "loop_available",
    "missing_requirement",
    "probe_loop",
]
