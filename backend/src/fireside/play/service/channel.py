"""The channel judge: after a seat speaks while others wait, decide whether the GM must step in first.

The judge is a gate between two queued floor actions, not an entry of the floor queue. Without a decision model it is
one LLM ruling. With ``llm.decision_models.channel_judge`` the decision model answers first, in typed choices with
probabilities: at or below the configured threshold for an intervention its answer stands and the queue goes on; above
it the judge's LLM reviews the turn with that answer as evidence and rules. Either way only ``apply_judgment`` changes
the floor, after every model call has returned.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Literal

from fireside_ioc import BaseService
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.repositories import TransactionScope
from pydantic import BaseModel

from fireside.agents.host import AgentHost
from fireside.models.agents import AgentTrace, TraceOutcome
from fireside.models.ids import AgentTraceId, GameId, SeatId, new_agent_trace_id
from fireside.models.llm import CallContext, DecisionAnswer, DecisionQuestion, DecisionRequest, DecisionResult, Purpose
from fireside.models.play import GameEvent, Seat, VoiceAction, WaitingAction
from fireside.play.prompts import CHANNEL_JUDGE_BASE, CHANNEL_JUDGE_REVIEW
from fireside.play.service.games import CONTRIBUTION_KINDS, gm_seat, judgment_due

if TYPE_CHECKING:
    from fireside.play.service.games import GameService
    from fireside.play.service.table import TableService

logger = logging.getLogger(__name__)


class JudgeDecision(BaseModel):
    decision: Literal["continue_queue", "gm_intervene"]
    reason: str = ""


ReasonCode = Literal[
    "physical_change",
    "force",
    "uncertain_outcome",
    "unqueued_addressee",
    "escalation",
    "table_dialogue",
    "queued_figure_addressed",
]
#: What a turn is, as the decision model classifies it: the judge prompt's grounds for each ruling, one per option.
REASONS: dict[ReasonCode, str] = {
    "physical_change": "The turn changes the world physically.",
    "force": "The turn attacks or uses force.",
    "uncertain_outcome": "The turn attempts something whose outcome is uncertain.",
    "unqueued_addressee": (
        "The turn addresses the environment, or someone who is neither in on_scene nor a voice entry in queue."
    ),
    "escalation": "The turn suddenly escalates the situation.",
    "table_dialogue": (
        "The turn is dialogue or discussion among the characters in on_scene: a plan, an opinion or a question."
    ),
    "queued_figure_addressed": "The turn speaks to a voice entry in queue, who answers it in their own line.",
}
#: The ruling. gm_intervene is offered first: the decision model leans toward a choice's first option, and a lean toward
#: an intervention is reviewed by the LLM, while a lean toward continuing would stand unreviewed.
FLOOR_QUESTION = DecisionQuestion(
    instructions="speaker has just taken turn. Must the Game Master step in before next acts?",
    options={
        "gm_intervene": (
            "Yes. The turn changes the world physically, attacks or uses force, attempts something whose outcome is "
            "uncertain, addresses the environment or someone who is neither in on_scene nor a voice entry in queue, "
            "or suddenly escalates the situation."
        ),
        "continue_queue": (
            "No. The turn is dialogue or discussion among the characters in on_scene, such as a plan, an opinion or a "
            "question to another character, or speech to a voice entry in queue, who answers it in their own line."
        ),
    },
)
REASON_QUESTION = DecisionQuestion(instructions="Which best describes turn?", options={**REASONS})
DECISION_QUESTIONS = {"floor": FLOOR_QUESTION, "reason": REASON_QUESTION}


class DecisionSignal(BaseModel):
    """The decision model's typed ruling on one turn and the threshold it was held to."""

    model: str
    floor: DecisionAnswer
    reason: ReasonCode
    reason_answer: DecisionAnswer
    threshold: float

    @property
    def intervene_probability(self) -> float:
        return self.floor.probabilities["gm_intervene"]

    @property
    def escalated(self) -> bool:
        """Strictly greater: a probability equal to the threshold leaves the queue to go on."""
        return self.intervene_probability > self.threshold

    def evidence(self) -> dict[str, object]:
        """What the reviewing LLM reads: the decision model's scores, reason and threshold, nothing else."""
        return {
            "model": self.model,
            "choice": self.floor.choice,
            "intervene_probability": self.intervene_probability,
            "probabilities": self.floor.probabilities,
            "confidence": self.floor.confidence,
            "threshold": self.threshold,
            "reason": self.reason,
            "reason_detail": REASONS[self.reason],
            "reason_probability": self.reason_answer.probabilities[self.reason],
            "reason_confidence": self.reason_answer.confidence,
        }


def _signal(result: DecisionResult, threshold: float) -> DecisionSignal:
    reason_answer = result.answers["reason"]
    reason = next(code for code in REASONS if code == reason_answer.choice)  # validated against these options
    return DecisionSignal(
        model=result.model,
        floor=result.answers["floor"],
        reason=reason,
        reason_answer=reason_answer,
        threshold=threshold,
    )


def _failure(subject: str, exc: Exception) -> JudgeDecision:
    """A failed ruling hands the floor to the GM with the failure as its reason, so the GM decides how to proceed."""
    if isinstance(exc, DomainError):
        detail = exc.message
    else:
        detail = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
    return JudgeDecision(decision="gm_intervene", reason=f"{subject} failed ({detail}); handing the floor to the GM.")


def _cancelled(exc: BaseException) -> bool:
    if isinstance(exc, DomainError):
        return exc.code in (ErrorCode.E_CANCELLED, ErrorCode.E_INTERRUPTED)
    return not isinstance(exc, Exception)


def _spoken_turn(events: Sequence[GameEvent]) -> tuple[GameEvent, ...]:
    """The speech and action one seat published together, from the first event on."""
    turn: list[GameEvent] = []
    for event in events:
        if event.kind not in CONTRIBUTION_KINDS or (turn and event.author_seat_id != turn[0].author_seat_id):
            break
        turn.append(event)
    return tuple(turn)


def _cast_member(seat: Seat) -> dict[str, object]:
    """A seated character on scene, with the aliases the table may call them by."""
    return {"name": seat.name, "role": seat.role, **({"aliases": list(seat.aliases)} if seat.aliases else {})}


def _actor(action: WaitingAction, by_id: dict[SeatId, Seat]) -> str:
    """Who owes a waiting action: the seated character, or the unseated figure the GM voices."""
    if isinstance(action, VoiceAction):
        return action.name
    seat = by_id.get(action.seat_id)
    return seat.name if seat else ""


def _queued(action: WaitingAction, by_id: dict[SeatId, Seat]) -> dict[str, str]:
    """One action still waiting on the floor, typed as the queue holds it."""
    return {"kind": action.kind, "name" if isinstance(action, VoiceAction) else "seat": _actor(action, by_id)}


class ChannelService(BaseService):
    agent_host: AgentHost
    transaction: TransactionScope
    game_service: GameService
    table_service: TableService

    async def judge(self, game_id: GameId) -> JudgeDecision | None:
        """Rule on the seat turn spoken while others still wait; None when no judgment is due."""
        game = await self.game_service.game(game_id)
        seats = await self.table_service.seats.for_game(game_id)
        gm = gm_seat(seats)
        if game.status != "active" or not judgment_due(game, gm):
            return None
        by_id = {s.id: s for s in seats}
        turn_seq = game.channel.unjudged_seq
        turn = _spoken_turn(await self.table_service.game_events.visible(game_id, gm.id, after_seq=turn_seq - 1))
        speaker = by_id.get(turn[0].author_seat_id) if turn and turn[0].author_seat_id else None
        # The seated cast on scene tells a seated character from an unseated extra the turn may address, and the
        # queue shows who still acts before the GM's next beat, the unseated figures the GM voices included. A decision
        # model reads exactly this context too, and nothing else of the game.
        context: dict[str, object] = {
            "scene": ", ".join(x for x in (game.scene.title, game.scene.time) if x) or "the current scene",
            "on_scene": [_cast_member(s) for s in seats if s.role != "gm" and s.on_scene],
            "speaker": speaker.name if speaker else "",
            "turn": [f"{e.kind}: {e.text}" for e in turn],
            "next": _actor(game.waiting[0], by_id),
            "queue": [_queued(action, by_id) for action in game.waiting],
        }
        ctx = CallContext(game_id=game_id, seat_id=gm.id)
        lane = self.agent_host.gateway.config.decision_model(Purpose.channel_judge)
        if lane is None:
            decision, _ = await self._review(context, ctx)
        else:
            decision = await self._decide(context, ctx, lane.intervention_threshold)
        async with self.transaction():
            await self.table_service.apply_judgment(
                game_id,
                turn_seq=turn_seq,
                intervene=decision.decision == "gm_intervene",
                reason=decision.reason,
            )
        return decision

    async def _review(
        self, context: dict[str, object], ctx: CallContext, signal: DecisionSignal | None = None
    ) -> tuple[JudgeDecision, AgentTraceId | None]:
        """The judge's LLM ruling, and its trace; a flagged turn's review also reads the decision model's evidence."""
        prompt = context if signal is None else {**context, "decision_model": signal.evidence()}
        instructions = CHANNEL_JUDGE_BASE if signal is None else f"{CHANNEL_JUDGE_BASE}\n\n{CHANNEL_JUDGE_REVIEW}"
        trace_context: dict[str, str | int] | None = (
            None if signal is None else {"stage": "review", "decision_trace": str(ctx.trace_id)}
        )
        review_ctx = ctx.model_copy(update={"trace_id": None})
        try:
            result = await self.agent_host.utility("gm", Purpose.channel_judge.value).run(
                prompt=json.dumps(prompt, ensure_ascii=False),
                instructions=instructions,
                output_type=JudgeDecision,
                ctx=review_ctx,
                max_tool_calls=0,
                trace_context=trace_context,
            )
        except Exception as exc:
            if _cancelled(exc):
                raise
            logger.warning(
                "channel judge failed for %s: %s", ctx.game_id, exc, exc_info=not isinstance(exc, DomainError)
            )
            return _failure("The channel judge", exc), None
        return result.output, result.trace.id

    async def _decide(self, context: dict[str, object], ctx: CallContext, threshold: float) -> JudgeDecision:
        """Ask the decision model first; only a flagged turn reaches the LLM review, and a failure reaches the GM."""
        gateway = self.agent_host.gateway
        trace_id = new_agent_trace_id()
        ctx = ctx.model_copy(update={"trace_id": trace_id})
        started = gateway.clock.now()
        request = DecisionRequest(state=context, questions=DECISION_QUESTIONS)
        result: DecisionResult | None = None
        signal: DecisionSignal | None = None
        decision: JudgeDecision | None = None
        decided_by = ""
        review_trace: AgentTraceId | None = None
        failure: BaseException | None = None
        try:
            try:
                result = await gateway.decide(Purpose.channel_judge, request, ctx=ctx)
            except Exception as exc:
                if _cancelled(exc):
                    raise
                logger.warning(
                    "decision model failed for %s: %s", ctx.game_id, exc, exc_info=not isinstance(exc, DomainError)
                )
                failure = exc
                # Never the LLM in its place: a failed decision model hands the floor to the GM, as a failed judge does.
                decision, decided_by = _failure("The decision model", exc), "failure"
                return decision
            signal = _signal(result, threshold)
            if not signal.escalated:
                decision, decided_by = (
                    JudgeDecision(
                        decision="continue_queue",
                        reason=(
                            f"The decision model put an intervention at {signal.intervene_probability:.3f}, "
                            f"not above the threshold {threshold}: {REASONS[signal.reason]}"
                        ),
                    ),
                    "decision_model",
                )
                return decision
            decision, review_trace = await self._review(context, ctx, signal)
            decided_by = "review" if review_trace is not None else "failure"
            return decision
        except BaseException as exc:
            failure = failure or exc
            raise
        finally:
            await self.agent_host.record(
                self._trace(
                    trace_id,
                    ctx,
                    started=started,
                    threshold=threshold,
                    request=request,
                    result=result,
                    signal=signal,
                    decision=decision,
                    decided_by=decided_by,
                    review_trace=review_trace,
                    failure=failure,
                )
            )

    def _trace(
        self,
        trace_id: AgentTraceId,
        ctx: CallContext,
        *,
        started: datetime,
        threshold: float,
        request: DecisionRequest,
        result: DecisionResult | None,
        signal: DecisionSignal | None,
        decision: JudgeDecision | None,
        decided_by: str,
        review_trace: AgentTraceId | None,
        failure: BaseException | None,
    ) -> AgentTrace:
        """The decision stage of one judged turn: who answered, the scores, the threshold, and the final ruling."""
        host = self.agent_host
        details = failure.details if isinstance(failure, DomainError) else {}
        outcome: TraceOutcome = "ok"
        if decision is None:
            outcome = "cancelled" if failure is None or _cancelled(failure) else "failed"
        elif result is None:
            outcome = "failed"
        error = None
        if failure is not None:
            error = (
                f"{failure.code.value}: {failure.message}"
                if isinstance(failure, DomainError)
                else f"{type(failure).__name__}: {failure}"
            )
        usage = result.usage if result is not None else None
        return AgentTrace(
            id=trace_id,
            role="gm",
            purpose=Purpose.channel_judge.value,
            outcome=outcome,
            started_at=started,
            ended_at=host.gateway.clock.now(),
            game_id=ctx.game_id,
            seat_id=ctx.seat_id,
            output={
                "stage": "decision_model",
                "floor": signal.floor.model_dump(mode="json") if signal else None,
                "reason": signal.reason if signal else None,
                "reason_answer": signal.reason_answer.model_dump(mode="json") if signal else None,
                "intervene_probability": signal.intervene_probability if signal else None,
                "threshold": threshold,
                "escalated": signal.escalated if signal else False,
                "final": {"decision": decision.decision, "reason": decision.reason, "by": decided_by}
                if decision
                else None,
                "review_trace": review_trace,
            },
            messages_json=json.dumps(request.model_dump(mode="json"), ensure_ascii=False)
            if host.config.keep_messages
            else None,
            requests=result.attempts if result is not None else int(details.get("attempts") or 0),
            tokens_in=usage.tokens_in if usage else 0,
            tokens_out=usage.tokens_out if usage else 0,
            cost_usd_micros=usage.cost_usd_micros if usage else 0,
            error=error,
            loop="decision_model",
            requested_model=result.requested_model if result is not None else _text(details.get("model")),
            model=result.model if result is not None else None,
            cost_unknown=usage.cost_unknown if usage else False,
        )


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


__all__ = ["ChannelService", "DecisionSignal", "JudgeDecision"]
