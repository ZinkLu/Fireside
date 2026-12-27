"""The World Interpreter Judge (`channel_judge`): decide whether the Narrator takes the floor before queued speakers.

The Judge is a gate between two queued floor actions, not an entry of the floor queue. It asks one typed Choice,
``floor``, through ``Gateway.decide``, whose route the gateway chose once at assembly: the decision model of
``llm.decision_models.channel_judge`` (TypeSafe's Jev) when it is configured and its credential is set, otherwise a
language model, the fast model, else the main model. A decision model answers with a probability for each option and a
confidence; a language model answers with its choice and, optionally, self-assessed scores and a short reason. With a
configured threshold, an intervention probability strictly above it gives the Narrator the floor and one at or below it
lets the queue go on; without a decision-model block, or without a probability, the choice decides. ``judge_reason``
gives the Narrator the answer as advisory evidence: the Narrator decides from the full context what the turn needs. A
failed Judge, or a configuration with nothing to judge, hands the floor to the Narrator with that stated; a failing
decision model is never answered by a language model instead. Only ``apply_judgment`` changes the floor, after the call
has returned.

The Judge reads a small public projection of the table and nothing else: the game's public profile, the shared persona
the game froze when it opened, the current scene with the latest public stage events before the turn, the seated cast
on scene, the turn itself, and the typed queue.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Literal

from fireside_docs.document import markdown_excerpt
from fireside_ioc import BaseService
from fireside_kernel.errors import DomainError, ErrorCode, ValidationError
from fireside_kernel.repositories import TransactionScope
from pydantic import BaseModel

from fireside_agents.host import AgentHost
from fireside_llm.decision import DecisionRoute
from fireside_models.agents import AgentTrace, TraceOutcome
from fireside_models.ids import AgentTraceId, GameId, SeatId, new_agent_trace_id
from fireside_models.llm import (
    CallContext,
    DecisionAnswer,
    DecisionQuestion,
    DecisionRequest,
    DecisionResult,
    DecisionScores,
    Purpose,
)
from fireside_models.module import ModuleContent
from fireside_models.play import EventKind, Game, GameEvent, Seat, VoiceAction, WaitingAction
from fireside_play.limits import MAX_GM_PERSONA_CHARS
from fireside_play.service.games import CONTRIBUTION_KINDS, gm_seat, judgment_due
from fireside_play.service.turns import gm_persona
from fireside_store.repos.rules import RuleRepository

if TYPE_CHECKING:
    from fireside_play.service.games import GameService
    from fireside_play.service.table import TableService

logger = logging.getLogger(__name__)

#: The one question the Judge answers, by either route. gm_intervene is offered first: a decision model leans toward a
#: choice's first option, and a lean toward an intervention reaches the Narrator, who decides what the turn needs.
FLOOR_QUESTION = DecisionQuestion(
    instructions=(
        "speaker has just taken turn. Must the Game Master take the floor before next acts? Weigh turn against "
        "progress, the current scene and what just happened in public; game_profile, the adventure and its rules; "
        "and gm_persona, how this Game Master paces the table and adjudicates."
    ),
    options={
        "gm_intervene": (
            "Yes. The turn changes the world physically, attacks or uses force, attempts something whose outcome is "
            "uncertain, addresses the environment or someone who is neither in on_scene nor a voice entry in queue, "
            "or suddenly escalates the situation; or, given progress and gm_persona, the scene needs the Game Master "
            "to rule or move it on now."
        ),
        "continue_queue": (
            "No. The turn is dialogue or discussion among the characters in on_scene, such as a plan, an opinion or a "
            "question to another character, or speech to a voice entry in queue, who answers it in their own line; "
            "and progress and gm_persona need no ruling or pacing from the Game Master before next speaks."
        ),
    },
)
DECISION_QUESTIONS = {"floor": FLOOR_QUESTION}
#: How many public stage events before the judged turn show the table's progress.
RECENT_EVENTS = 6
#: Each recent event keeps at most this many characters of its text, from its end, which is nearest the present.
RECENT_CHARS = 280
#: How far back, in events of any kind, the judge looks for them, so a long game is never read in full.
RECENT_WINDOW = 60
#: The stage events that show public progress: narration, what was said and done, rolls, scene changes and table
#: notices such as a silence. Whispers, clues, notes, state changes and calculations are private or GM-side.
PROGRESS_KINDS: tuple[EventKind, ...] = ("narration", "speech", "action", "roll", "scene", "system")
#: Where the judge's ruling came from.
DecidedBy = Literal["decision_model", "failure"]
NOT_CONFIGURED = (
    "No decision model or language model is configured for the channel judge (llm.decision_models.channel_judge, "
    "llm.slots), so none judged this turn; handing the floor to the GM."
)


class JudgeDecision(BaseModel):
    decision: Literal["continue_queue", "gm_intervene"]
    reason: str = ""


class DecisionSignal(BaseModel):
    """The typed answer on one turn, whose scores they are, and the threshold it was held to."""

    model: str
    floor: DecisionAnswer
    #: None when no decision-model block is configured: a language model's choice then decides.
    threshold: float | None
    scores: DecisionScores = "decision_model"

    @property
    def intervene_probability(self) -> float | None:
        return self.floor.probabilities.get("gm_intervene")

    @property
    def escalated(self) -> bool:
        """Strictly greater than the threshold; with no threshold or no probability, the choice decides."""
        p = self.intervene_probability
        if self.threshold is None or p is None:
            return self.floor.choice == "gm_intervene"
        return p > self.threshold

    def _evidence(self) -> str:
        p, confidence, threshold = self.intervene_probability, self.floor.confidence, self.threshold
        if self.scores == "decision_model" and p is not None and confidence is not None and threshold is not None:
            return f"P(gm_intervene) = {p:.3f}, confidence {confidence:.3f}, threshold {threshold:g}"
        parts = [f"it chose {self.floor.choice}"]
        if p is not None:
            parts.append(f"self-reported P(gm_intervene) = {p:.3f}")
        if confidence is not None:
            parts.append(f"self-reported confidence {confidence:.3f}")
        if threshold is None:
            parts.append("no threshold is configured, so its choice decides")
        elif p is None:
            parts.append(f"threshold {threshold:g}, but it gave no probability, so its choice decides")
        else:
            parts.append(f"threshold {threshold:g}")
        return ", ".join(parts)

    def ruling(self) -> JudgeDecision:
        """The floor ruling this answer makes: an intervention when it escalates, the queue going on otherwise."""
        evidence = self._evidence()
        if self.scores == "decision_model":
            continued = f"The decision model {self.model} let the queue go on: {evidence}."
            flagged = f"A very lightweight decision model ({self.model}) flagged this turn for the GM: {evidence}."
        else:
            note = f' Its note: "{self.floor.reason}".' if self.floor.reason else ""
            continued = f"The language model {self.model} let the queue go on: {evidence}.{note}"
            flagged = (
                f"A language model ({self.model}), judging in place of a decision model, flagged this turn for the GM: "
                f"{evidence}. Its scores are self-assessed, not calibrated.{note}"
            )
        if not self.escalated:
            return JudgeDecision(decision="continue_queue", reason=continued)
        return JudgeDecision(
            decision="gm_intervene",
            reason=(
                f"{flagged} This is advisory evidence, not an instruction: decide from the full current context what "
                "the turn needs."
            ),
        )


def _failure(exc: Exception, judge: str) -> JudgeDecision:
    """A failed judge hands the floor to the GM with the failure as its reason, so the GM decides."""
    if isinstance(exc, DomainError):
        detail = exc.message
    else:
        detail = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
    return JudgeDecision(decision="gm_intervene", reason=f"{judge} failed ({detail}); handing the floor to the GM.")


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


def public_progress(event: GameEvent) -> bool:
    """Whether an event shows public progress: a stage event everyone on scene received when it happened."""
    return event.kind in PROGRESS_KINDS and event.visibility.kind == "scene"


def _tail(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= RECENT_CHARS else f"…{text[-(RECENT_CHARS - 1) :]}"


def _progress_entry(event: GameEvent, by_id: dict[SeatId, Seat]) -> str:
    """One public stage event in a line: who did what, or the table notice, its text cut to its latest part."""
    text = event.text
    if event.kind == "roll" and (roll := event.detail.roll) is not None and roll.target is not None:
        verdict = "" if roll.success is None else ", success" if roll.success else ", failure"
        text = f"{text} against {roll.target}{verdict}"
    if event.kind in ("narration", *CONTRIBUTION_KINDS):
        seat = by_id.get(event.author_seat_id) if event.author_seat_id else None
        author = event.detail.voice or ("GM" if seat is None or seat.role == "gm" else seat.name)
        return f"{author} {event.kind}: {_tail(text)}"
    return f"{event.kind}: {_tail(text)}"


def game_profile(content: ModuleContent, rules_title: str | None) -> dict[str, str]:
    """The game's public profile: the adventure's title, its lobby card text and the rules it plays by.

    The card text is the excerpt every player reads in the lobby (at most 140 characters), or for a version without a
    card the same excerpt of its public introduction. The host premise and the module's other documents are not public.
    """
    card = content.front_page_card
    return {
        "title": content.title,
        "description": card.description if card is not None else markdown_excerpt(content.introduction),
        "rules": rules_title or "none: outcomes follow the fiction",
    }


def decision_context(
    game: Game,
    seats: Sequence[Seat],
    turn: Sequence[GameEvent],
    recent: Sequence[GameEvent],
    *,
    profile: dict[str, str],
) -> dict[str, object]:
    """What the decision model reads, and nothing else of the game.

    `recent` holds the public stage events before the turn; the latest `RECENT_EVENTS` of them show the table's
    progress. The seated cast on scene tells a seated character from an unseated extra the turn may address, and the
    queue shows who still acts before the Narrator's next beat, the unseated figures the Narrator voices included.
    """
    by_id = {s.id: s for s in seats}
    speaker = by_id.get(turn[0].author_seat_id) if turn and turn[0].author_seat_id else None
    return {
        "game_profile": profile,
        "gm_persona": gm_persona(game)[:MAX_GM_PERSONA_CHARS],
        "progress": {
            "scene": ", ".join(x for x in (game.scene.title, game.scene.time) if x) or "the current scene",
            "recent": [_progress_entry(e, by_id) for e in recent if public_progress(e)][-RECENT_EVENTS:],
        },
        "on_scene": [_cast_member(s) for s in seats if s.role != "gm" and s.on_scene],
        "speaker": speaker.name if speaker else "",
        "turn": [f"{e.kind}: {e.text}" for e in turn],
        "next": _actor(game.waiting[0], by_id),
        "queue": [_queued(action, by_id) for action in game.waiting],
    }


class ChannelService(BaseService):
    agent_host: AgentHost
    transaction: TransactionScope
    game_service: GameService
    table_service: TableService
    rule_snapshots: RuleRepository

    async def judge(self, game_id: GameId) -> JudgeDecision | None:
        """Rule on the seat turn spoken while others still wait; None when no judgment is due."""
        game = await self.game_service.game(game_id)
        seats = await self.table_service.seats.for_game(game_id)
        gm = gm_seat(seats)
        if game.status != "active" or not judgment_due(game, gm):
            return None
        turn_seq = game.channel.unjudged_seq
        events = self.table_service.game_events
        turn = _spoken_turn(await events.visible(game_id, gm.id, after_seq=turn_seq - 1))
        recent = await events.visible(
            game_id,
            gm.id,
            after_seq=max(0, turn_seq - 1 - RECENT_WINDOW),
            before_seq=turn_seq,
            kinds=PROGRESS_KINDS,
            where=public_progress,
            limit=RECENT_EVENTS,
        )
        context = decision_context(game, seats, turn, recent, profile=await self.public_profile(game))
        decision = await self._decide(context, CallContext(game_id=game_id, seat_id=gm.id))
        async with self.transaction():
            await self.table_service.apply_judgment(
                game_id,
                turn_seq=turn_seq,
                intervene=decision.decision == "gm_intervene",
                reason=decision.reason,
            )
        return decision

    async def public_profile(self, game: Game) -> dict[str, str]:
        """The game's public profile from its frozen module version and the title of its frozen rule snapshot."""
        content = (await self.game_service.version(game)).content
        title = await self.rule_snapshots.snapshot_title(game.rule_snapshot_id) if game.rule_snapshot_id else None
        return game_profile(content, title)

    async def _decide(self, context: dict[str, object], ctx: CallContext) -> JudgeDecision:
        """Ask the gateway's decision route and apply the threshold; a failure, or no route, reaches the Narrator."""
        gateway = self.agent_host.gateway
        route = gateway.decision_route(Purpose.channel_judge)
        trace_id = new_agent_trace_id()
        ctx = ctx.model_copy(update={"trace_id": trace_id})
        started = gateway.clock.now()
        request = DecisionRequest(state=context, questions=DECISION_QUESTIONS)
        result: DecisionResult | None = None
        signal: DecisionSignal | None = None
        decision: JudgeDecision | None = None
        decided_by: DecidedBy = "failure"
        failure: BaseException | None = None
        try:
            if route is None:
                # Nothing can judge: every judged turn goes to the Narrator.
                logger.warning("nothing can judge the channel of %s", ctx.game_id)
                failure = ValidationError(
                    "No decision model or language model is configured for channel_judge",
                    {"key": f"llm.decision_models.{Purpose.channel_judge.value}"},
                )
                decision = JudgeDecision(decision="gm_intervene", reason=NOT_CONFIGURED)
                return decision
            try:
                # The route was chosen at assembly: a failure here reaches the Narrator and never switches routes.
                result = await gateway.decide(Purpose.channel_judge, request, ctx=ctx)
            except Exception as exc:
                if _cancelled(exc):
                    raise
                logger.warning(
                    "channel judge failed for %s: %s", ctx.game_id, exc, exc_info=not isinstance(exc, DomainError)
                )
                failure = exc
                judge = (
                    "The decision model"
                    if route.decision_model is not None
                    else "The language model judging in place of a decision model"
                )
                decision = _failure(exc, judge)
                return decision
            signal = DecisionSignal(
                model=result.model, floor=result.answers["floor"], threshold=route.threshold, scores=result.scores
            )
            decision, decided_by = signal.ruling(), "decision_model"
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
                    route=route,
                    request=request,
                    result=result,
                    signal=signal,
                    decision=decision,
                    decided_by=decided_by,
                    failure=failure,
                )
            )

    def _trace(
        self,
        trace_id: AgentTraceId,
        ctx: CallContext,
        *,
        started: datetime,
        route: DecisionRoute | None,
        request: DecisionRequest,
        result: DecisionResult | None,
        signal: DecisionSignal | None,
        decision: JudgeDecision | None,
        decided_by: DecidedBy,
        failure: BaseException | None,
    ) -> AgentTrace:
        """One judged turn: the assembled route and why, the floor answer and whose scores they are, the threshold,
        and the ruling with where it came from."""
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
                "route": route.describe() if route is not None else None,
                "scores": route.scores if route is not None else None,
                "floor": signal.floor.model_dump(mode="json") if signal else None,
                "intervene_probability": signal.intervene_probability if signal else None,
                "threshold": route.threshold if route is not None else None,
                "escalated": signal.escalated if signal else False,
                "final": {"decision": decision.decision, "reason": decision.reason, "by": decided_by}
                if decision
                else None,
            },
            messages_json=json.dumps(request.model_dump(mode="json"), ensure_ascii=False)
            if host.config.keep_messages
            else None,
            requests=result.attempts if result is not None else int(details.get("attempts") or 0),
            tokens_in=usage.tokens_in if usage else 0,
            tokens_out=usage.tokens_out if usage else 0,
            tokens_cache_read=usage.tokens_cache_read if usage else 0,
            cost_usd_micros=usage.cost_usd_micros if usage else 0,
            error=error,
            loop="decision_model",
            requested_model=result.requested_model
            if result is not None
            else _text(details.get("model")) or (route.model if route is not None else None),
            model=result.model if result is not None else None,
            cost_unknown=usage.cost_unknown if usage else False,
        )


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


__all__ = [
    "DECISION_QUESTIONS",
    "FLOOR_QUESTION",
    "ChannelService",
    "DecisionSignal",
    "JudgeDecision",
    "decision_context",
    "game_profile",
    "public_progress",
]
