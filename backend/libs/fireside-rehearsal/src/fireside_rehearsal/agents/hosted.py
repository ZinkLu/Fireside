"""rehearsal 的 Agent 端口 → ``fireside_agents`` 实例（20-agents.md §3；07-rehearsal.md §3.2）。

这里只做两件事：按 ``CallContext`` 从 ``AgentHost`` 取出对应的实例（档案现场读取），
以及把实例的受限输出改写成本包的领域对象（``TurnResult`` / ``Summary`` / ``Direction``）。
提示词与工具在 ``fireside_agents.roles``。
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Any

from fireside_agents import AgentHost
from fireside_agents.contracts import SeatInfo, StateDigest, TurnHints
from fireside_agents.outputs import triple_dict
from fireside_kernel.triple import Triple
from fireside_llm import CallContext

from fireside_rehearsal.application.lenses import UowAuthorLens
from fireside_rehearsal.domain.model import Achievement, CandidateSketch, Deviation, Direction, Summary, Usage
from fireside_rehearsal.domain.ports import TurnResult

logger = logging.getLogger(__name__)


def _ctx(attribution: Any) -> CallContext:
    return attribution if isinstance(attribution, CallContext) else CallContext()


class _Hosted:
    def __init__(self, host: AgentHost, uow_factory: Callable[..., Any] | None = None) -> None:
        self.host = host
        self.uow_factory = uow_factory

    def _author_lens(self, ctx: CallContext) -> UowAuthorLens | None:
        if self.uow_factory is None or not ctx.channel_id or not ctx.act_id:
            return None
        return UowAuthorLens(self.uow_factory, channel_id=ctx.channel_id, act_id=ctx.act_id)


class HostedActorAgent(_Hosted):
    def take_turn(self, ctx: Any, seat: SeatInfo, hints: TurnHints, attribution: Any) -> TurnResult:
        call = _ctx(attribution)
        instance = self.host.actor(call.channel_id or "", seat.seat_id)
        context_text = ctx.as_text() if hasattr(ctx, "as_text") else str(ctx)
        res = instance.take_turn(context_text, seat, hints, call)
        out = res.output
        speech = (out.speech or "").strip() or None
        action = (out.action or "").strip() or None
        if speech is None and action is None:
            logger.info("actor %s produced neither speech nor action; recording silence", seat.seat_id)
            action = "沉默了片刻。"
        return TurnResult(
            speech=speech,
            action=action,
            structured=triple_dict(out.structured),
            request_sub_channel=out.request_sub_channel.model_dump() if out.request_sub_channel else None,
            check_request=out.check_request.model_dump() if out.check_request else None,
            inner_monologues=res.inner_monologues,
        )


class HostedDirectorAgent(_Hosted):
    def instruct(self, direction: Direction, digest: StateDigest, seat: SeatInfo, attribution: Any) -> str:
        call = _ctx(attribution)
        inst = self.host.director(call.channel_id or "")
        placeholders = "；".join(p.function for p in direction.placeholders)
        deps = self.host.deps(inst, call, author_lens=self._author_lens(call))
        return inst.instruct(direction.text, placeholders, digest.as_text(), seat, deps)

    def pick_next(self, digest: StateDigest, candidates: Sequence[SeatInfo], attribution: Any) -> str:
        if len(candidates) == 1:
            return candidates[0].seat_id
        call = _ctx(attribution)
        inst = self.host.director(call.channel_id or "")
        try:
            picked = inst.pick_next(digest.as_text(), candidates, self.host.deps(inst, call))
            if picked in {c.seat_id for c in candidates}:
                return picked
        except Exception:  # noqa: BLE001 - 选人失败退回轮流
            logger.warning("director pick_next failed; falling back to first candidate", exc_info=True)
        return candidates[0].seat_id


class HostedNarratorAgent(_Hosted):
    def narrate(self, kind: str, source_text: str, digest: StateDigest, attribution: Any) -> str:
        call = _ctx(attribution)
        inst = self.host.narrator(call.channel_id or "")
        return inst.narrate(kind, source_text, digest.as_text(), self.host.deps(inst, call))


class HostedSummaryAgent(_Hosted):
    def summarize(
        self,
        direction: Direction | None,
        events: Sequence[Any],
        facts: Sequence[Any],
        digest: StateDigest,
        attribution: Any,
    ) -> Summary:
        call = _ctx(attribution)
        inst = self.host.summarizer(call.channel_id or "")
        ev_lines = [f"[{e.id}] {getattr(e, 'speaker', '') or ''}{e.kind}: {e.content.text}" for e in events]
        fact_lines = [f"[{f.id}] {f.statement}" for f in facts]
        deps = self.host.deps(inst, call, author_lens=self._author_lens(call))
        res = inst.summarize(direction.text if direction else "", ev_lines, fact_lines, digest.entity_index, deps)
        out, trace = res.output, res.trace
        return Summary(
            achievement=tuple(
                Achievement(goal=a.goal, status=a.status, evidence_event_ids=tuple(a.evidence_event_ids))
                for a in out.achievement
            ),
            deviations=tuple(
                Deviation(kind=d.kind, text=d.text, evidence_event_ids=tuple(d.evidence_event_ids))
                for d in out.deviations
            ),
            candidates=tuple(
                CandidateSketch(
                    statement=c.statement,
                    structured=Triple.from_dict(triple_dict(c.structured)),
                    gate1_reason=c.gate1_reason,
                    source_event_ids=tuple(c.source_event_ids),
                )
                for c in out.candidates
            ),
            facts_invoked=tuple(out.facts_invoked),
            model=None,
            usage=Usage(
                calls=1,
                tokens_in=trace.tokens_in,
                tokens_out=trace.tokens_out,
                cost_usd_micros=trace.cost_usd_micros,
            ),
        )


class HostedDirectionAssistant(_Hosted):
    def suggest(self, axis: str, values: Sequence[str], digest: StateDigest, attribution: Any) -> list[dict[str, str]]:
        call = _ctx(attribution)
        inst = self.host.direction_assistant(call.channel_id or "")
        deps = self.host.deps(inst, call, author_lens=self._author_lens(call))
        out = inst.suggest(axis, values, digest.as_text(), deps)
        return [{"axis_value": s.axis_value, "text": s.text} for s in out.suggestions]


class HostedDriverAgent(_Hosted):
    def propose_direction(self, kind: str, digest: StateDigest, attribution: Any) -> Direction:
        call = _ctx(attribution)
        inst = self.host.driver(call.channel_id or "")
        deps = self.host.deps(inst, call, author_lens=self._author_lens(call))
        out = inst.propose(kind, digest.as_text(), deps)
        text = out.text.strip() or "让局面向前推进一步。"
        return Direction(text=text, granularity=out.granularity, kind=kind)  # type: ignore[arg-type]


__all__ = [
    "HostedActorAgent",
    "HostedDirectionAssistant",
    "HostedDirectorAgent",
    "HostedDriverAgent",
    "HostedNarratorAgent",
    "HostedSummaryAgent",
]
