"""演员回合进行中的台词（30-contracts/02-realtime.md §回合草稿；07-rehearsal.md §4.3）。

``TurnDraftSink`` 的实时推送实现：同一回合两帧之间至少隔 ``interval_s``，压着的那段由定时器补发；
``end`` 时立即发出最后一段并忘掉这一回合。帧不经领域事件、不进续传缓冲、没有 id——载荷是累计全文，
断线期间漏掉的由下一帧补齐。受众与这一回合将要落下的台词相同（``LiveTurn.audience_seat_ids``），作者全收。
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from fireside_server.broadcaster import Broadcaster, Visibility

if TYPE_CHECKING:
    from fireside_rehearsal.domain.ports import LiveTurn, TurnDraft

logger = logging.getLogger(__name__)

EVENT = "turn.draft"


@dataclass
class _Pacing:
    sent_at: float = float("-inf")
    pending: TurnDraft | None = None
    timer: asyncio.TimerHandle | None = None


class BroadcastTurnDrafts:
    """所有方法都在事件循环线程上调用：引擎的输出回调在 run 任务里同步触发。"""

    def __init__(self, broadcaster: Broadcaster, *, interval_s: float) -> None:
        self.broadcaster, self.interval_s = broadcaster, interval_s
        self._turns: dict[str, _Pacing] = {}

    def update(self, turn: LiveTurn, draft: TurnDraft) -> None:
        pacing = self._turns.setdefault(turn.turn_id, _Pacing())
        pacing.pending = draft
        wait = pacing.sent_at + self.interval_s - time.monotonic()
        if wait <= 0:
            self._flush(turn, pacing)
        elif pacing.timer is None:
            pacing.timer = asyncio.get_running_loop().call_later(wait, self._flush, turn, pacing)

    def end(self, turn: LiveTurn) -> None:
        pacing = self._turns.pop(turn.turn_id, None)
        if pacing is not None:
            self._flush(turn, pacing)

    def _flush(self, turn: LiveTurn, pacing: _Pacing) -> None:
        if pacing.timer is not None:
            pacing.timer.cancel()
            pacing.timer = None
        draft, pacing.pending = pacing.pending, None
        if draft is None:
            return
        pacing.sent_at = time.monotonic()
        data = {
            "ts": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "channel_id": turn.channel_id,
            "act_id": turn.act_id,
            "run_id": turn.run_id,
            "payload": {
                "turn_id": turn.turn_id,
                "seat_id": turn.seat_id,
                "sub_channel_id": turn.sub_channel_id,
                "speech": draft.speech,
                "action": draft.action,
            },
        }
        vis = Visibility("audience", seats=frozenset(turn.audience_seat_ids))
        self.broadcaster.emit(("channel", turn.channel_id), EVENT, data, vis, durable=False)


__all__ = ["EVENT", "BroadcastTurnDrafts"]
