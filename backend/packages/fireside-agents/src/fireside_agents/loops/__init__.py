"""Select the implementation of a configured loop. LoopName defines the YAML and API choices."""

from __future__ import annotations

import shutil
from collections.abc import Awaitable, Callable
from typing import get_args

from fireside_kernel.errors import ValidationError

from fireside_agents.compaction import WindowStore
from fireside_agents.config import AgentsConfig
from fireside_agents.loop import AgentLoop
from fireside_llm.gateway import Gateway
from fireside_models.agents import AgentTrace, LoopName, LoopStatus

KNOWN_LOOPS: tuple[LoopName, ...] = get_args(LoopName)


def _check_name(name: str) -> None:
    if name not in KNOWN_LOOPS:
        raise ValidationError("Unknown agent loop", {"loop": name, "allowed": sorted(KNOWN_LOOPS)})


def loop_available(name: str) -> bool:
    return missing_requirement(name) is None


def missing_requirement(name: str) -> str | None:
    if name not in KNOWN_LOOPS:
        return f"Unknown agent loop: {name}"
    if name == "codex" and shutil.which("codex") is None:
        return "Install Codex CLI on PATH and run codex login."
    return None


async def probe_loop(name: str, gateway: Gateway) -> LoopStatus:
    "Determine whether this engine can run with the current gateway."
    _check_name(name)
    if name == "codex":
        from fireside_agents.loops.codex import probe_auth

        return await probe_auth()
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
    record: Callable[[AgentTrace], Awaitable[None]] | None = None,
) -> AgentLoop:
    "Construct the registered implementation."
    _check_name(name)
    if name == "codex":
        from fireside_agents.loops.codex import CodexLoop

        return CodexLoop(gateway)
    from fireside_agents.loops.pydantic_ai import PydanticAiLoop

    return PydanticAiLoop(gateway, config=config or AgentsConfig(), windows=windows, record=record)


__all__ = ["KNOWN_LOOPS", "build_loop", "loop_available", "missing_requirement", "probe_loop"]
