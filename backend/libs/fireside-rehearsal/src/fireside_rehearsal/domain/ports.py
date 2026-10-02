"""rehearsal 端口（07-rehearsal.md §3）。Agent 端口是无状态服务：输入全部来自本回合（INV-2）。

``SeatInfo`` / ``StateDigest`` / ``TurnHints`` 定义在 ``fireside_agents.contracts``（实例层也要用），这里再导出。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from fireside_agents.contracts import SeatInfo, StateDigest, TurnHints
from fireside_kernel.repositories import Repositories

from fireside_rehearsal.domain.model import Direction, DirectionSuggestion, Summary


@dataclass(frozen=True, kw_only=True)
class TurnResult:
    speech: str | None = None
    action: str | None = None
    structured: dict[str, Any] | None = None
    request_sub_channel: dict[str, Any] | None = None
    check_request: dict[str, Any] | None = None
    inner_monologues: tuple[str, ...] = ()  # 本回合的内心独白（落成受众仅本席位的事件，20-agents.md §5）


class ActorAgent(Protocol):
    async def take_turn(self, ctx: Any, seat: SeatInfo, hints: TurnHints, attribution: Any) -> TurnResult: ...


class DirectorAgent(Protocol):
    async def instruct(self, direction: Direction, digest: StateDigest, seat: SeatInfo, attribution: Any) -> str: ...
    async def pick_next(self, digest: StateDigest, candidates: Sequence[SeatInfo], attribution: Any) -> str: ...


class NarratorAgent(Protocol):
    async def narrate(self, kind: str, source_text: str, digest: StateDigest, attribution: Any) -> str: ...


class SummaryAgent(Protocol):
    async def summarize(
        self,
        direction: Direction | None,
        events: Sequence[Any],
        facts: Sequence[Any],
        digest: StateDigest,
        attribution: Any,
    ) -> Summary: ...


class DirectionAssistant(Protocol):
    async def suggest(
        self, axis: str, values: Sequence[str], digest: StateDigest, attribution: Any
    ) -> list[DirectionSuggestion]: ...


class DriverAgent(Protocol):
    async def propose_direction(self, kind: str, digest: StateDigest, attribution: Any) -> Direction: ...


class RehearsalRepos(Repositories, Protocol):
    @property
    def act_records(self) -> Any: ...
    @property
    def runs(self) -> Any: ...
    @property
    def advance_tasks(self) -> Any: ...
    @property
    def acts(self) -> Any: ...
    @property
    def branches(self) -> Any: ...
    @property
    def channels(self) -> Any: ...
    @property
    def seats(self) -> Any: ...
    @property
    def events(self) -> Any: ...
    @property
    def entities(self) -> Any: ...


__all__ = [
    "ActorAgent",
    "DirectionAssistant",
    "DirectorAgent",
    "DriverAgent",
    "NarratorAgent",
    "RehearsalRepos",
    "SeatInfo",
    "StateDigest",
    "SummaryAgent",
    "TurnHints",
    "TurnResult",
]
