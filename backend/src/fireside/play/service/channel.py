"""The channel judge: after a seat speaks while others wait, decide whether the GM must step in first."""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, Literal

from fireside_ioc import BaseService
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.repositories import TransactionScope
from pydantic import BaseModel, Field

from fireside.agents.host import AgentHost
from fireside.models.ids import GameId
from fireside.models.llm import CallContext, Purpose
from fireside.play.prompts import CHANNEL_JUDGE_BASE
from fireside.play.service.games import gm_seat, unjudged_turn
from fireside.store.repos.games import SeatAgentSessionRepository

if TYPE_CHECKING:
    from fireside.play.service.games import GameService
    from fireside.play.service.table import TableService

logger = logging.getLogger(__name__)


class JudgeDecision(BaseModel):
    decision: Literal["continue_queue", "gm_intervene"]
    reason: str = Field("", max_length=500)


#: A failed judgment keeps the queue moving; the hard per-kick caps still bound the AI chain.
FALLBACK = JudgeDecision(decision="continue_queue", reason="The channel judge was unavailable.")


class ChannelService(BaseService):
    agent_host: AgentHost
    transaction: TransactionScope
    game_service: GameService
    table_service: TableService
    seat_agent_sessions: SeatAgentSessionRepository

    async def judge(self, game_id: GameId) -> JudgeDecision | None:
        """Judge the latest unjudged seat turn while the queue still waits; None when nothing is due."""
        game = await self.game_service.game(game_id)
        seats = await self.table_service.seats.for_game(game_id)
        gm = gm_seat(seats)
        by_id = {s.id: s for s in seats}
        session = await self.seat_agent_sessions.get(gm.id)
        fresh = await self.table_service.game_events.visible(
            game_id, gm.id, after_seq=session.last_synced_seq if session else 0
        )
        turn = unjudged_turn(game, gm, fresh)
        if not turn or not game.pending_speakers or not gm.is_ai:
            return None
        speaker = by_id[turn[0].author_seat_id] if turn[0].author_seat_id in by_id else None
        upcoming = by_id.get(game.pending_speakers[0])
        prompt = json.dumps(
            {
                "scene": ", ".join(x for x in (game.scene.title, game.scene.time) if x) or "the current scene",
                "speaker": speaker.name if speaker else "",
                "turn": [f"{e.kind}: {e.text}" for e in turn],
                "next": upcoming.name if upcoming else "",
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
            decision = FALLBACK
        except Exception:
            logger.warning("channel judge crashed for %s", game_id, exc_info=True)
            decision = FALLBACK
        async with self.transaction():
            await self.table_service.apply_judgment(
                game_id,
                through_seq=turn[-1].seq,
                queue=game.pending_speakers,
                intervene=decision.decision == "gm_intervene",
                reason=decision.reason,
            )
        return decision


__all__ = ["FALLBACK", "ChannelService", "JudgeDecision"]
