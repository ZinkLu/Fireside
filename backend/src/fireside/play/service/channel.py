"""The channel judge: after a seat speaks while others wait, decide whether the GM must step in first.

The judge is a gate between two queued floor actions, not an entry of the floor queue.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from typing import TYPE_CHECKING, Literal

from fireside_ioc import BaseService
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.repositories import TransactionScope
from pydantic import BaseModel

from fireside.agents.host import AgentHost
from fireside.models.ids import GameId, SeatId
from fireside.models.llm import CallContext, Purpose
from fireside.models.play import GameEvent, Seat, VoiceAction, WaitingAction
from fireside.play.prompts import CHANNEL_JUDGE_BASE
from fireside.play.service.games import CONTRIBUTION_KINDS, gm_seat, judgment_due

if TYPE_CHECKING:
    from fireside.play.service.games import GameService
    from fireside.play.service.table import TableService

logger = logging.getLogger(__name__)


class JudgeDecision(BaseModel):
    decision: Literal["continue_queue", "gm_intervene"]
    reason: str = ""


#: A failed judgment hands the floor to the GM so the failure is surfaced and the GM decides how to proceed.
FALLBACK = JudgeDecision(
    decision="gm_intervene",
    reason="The channel judge failed; handing the floor to the GM.",
)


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
        # queue shows who still acts before the GM's next beat, the unseated figures the GM voices included.
        prompt = json.dumps(
            {
                "scene": ", ".join(x for x in (game.scene.title, game.scene.time) if x) or "the current scene",
                "on_scene": [_cast_member(s) for s in seats if s.role != "gm" and s.on_scene],
                "speaker": speaker.name if speaker else "",
                "turn": [f"{e.kind}: {e.text}" for e in turn],
                "next": _actor(game.waiting[0], by_id),
                "queue": [_queued(action, by_id) for action in game.waiting],
            },
            ensure_ascii=False,
        )
        try:
            result = await self.agent_host.utility("gm", Purpose.channel_judge.value).run(
                prompt=prompt,
                instructions=CHANNEL_JUDGE_BASE,
                output_type=JudgeDecision,
                ctx=CallContext(game_id=game_id, seat_id=gm.id),
                max_tool_calls=0,
            )
            decision = result.output
        except DomainError as exc:
            if exc.code in (ErrorCode.E_CANCELLED, ErrorCode.E_INTERRUPTED):
                raise
            logger.warning("channel judge failed for %s: %s", game_id, exc)
            decision = JudgeDecision(
                decision="gm_intervene",
                reason=f"The channel judge failed ({exc.message}); handing the floor to the GM.",
            )
        except Exception as exc:
            logger.warning("channel judge crashed for %s", game_id, exc_info=True)
            detail = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
            decision = JudgeDecision(
                decision="gm_intervene",
                reason=f"The channel judge failed ({detail}); handing the floor to the GM.",
            )
        async with self.transaction():
            await self.table_service.apply_judgment(
                game_id,
                turn_seq=turn_seq,
                intervene=decision.decision == "gm_intervene",
                reason=decision.reason,
            )
        return decision


__all__ = ["FALLBACK", "ChannelService", "JudgeDecision"]
