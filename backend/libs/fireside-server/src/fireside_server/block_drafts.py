"""模型边写边显示的稿纸块（30-contracts/02-realtime.md §块草稿；07-rehearsal.md §4.3，D-070）。

``BlockDraftSink`` 的实时推送实现：同一块两帧之间至少隔 ``interval_s``，压着的那段由定时器补发；
``end`` 时立即发出这一组每块的最后一段并忘掉它们。帧不经领域事件、不进续传缓冲、没有 id——载荷是累计全文，
断线期间漏掉的由下一帧补齐。受众与这一块落库后的事件相同（``LiveBlock.audience_seat_ids``），作者全收。
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from fireside_server.broadcaster import Broadcaster, Visibility

if TYPE_CHECKING:
    from fireside_rehearsal.domain.ports import LiveBlock

logger = logging.getLogger(__name__)

EVENT = "block.draft"


@dataclass
class _Pacing:
    block: LiveBlock
    sent: str = ""  # 最近一次发出的全文
    sent_at: float = float("-inf")
    pending: str | None = None
    timer: asyncio.TimerHandle | None = None


class BroadcastBlockDrafts:
    """所有方法都在事件循环线程上调用：引擎的输出回调在 run 任务里同步触发。"""

    def __init__(self, broadcaster: Broadcaster, *, interval_s: float) -> None:
        self.broadcaster, self.interval_s = broadcaster, interval_s
        self._blocks: dict[tuple[str, str], _Pacing] = {}

    def update(self, block: LiveBlock, text: str) -> None:
        pacing = self._blocks.setdefault((block.unit_id, block.block_id), _Pacing(block=block))
        if text == (pacing.pending if pacing.pending is not None else pacing.sent):
            return
        pacing.block, pacing.pending = block, text
        wait = pacing.sent_at + self.interval_s - time.monotonic()
        if wait <= 0:
            self._flush(pacing)
        elif pacing.timer is None:
            pacing.timer = asyncio.get_running_loop().call_later(wait, self._flush, pacing)

    def end(self, unit_id: str) -> None:
        for key in [key for key in self._blocks if key[0] == unit_id]:
            self._flush(self._blocks.pop(key))

    def _flush(self, pacing: _Pacing) -> None:
        if pacing.timer is not None:
            pacing.timer.cancel()
            pacing.timer = None
        text, pacing.pending = pacing.pending, None
        if text is None:
            return
        pacing.sent, pacing.sent_at = text, time.monotonic()
        block = pacing.block
        author: dict[str, Any] = {"seat_id": block.author_seat_id} if block.author_seat_id else {"role": "driver"}
        data = {
            "ts": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            "channel_id": block.channel_id,
            "act_id": block.act_id,
            "run_id": block.run_id,
            "payload": {
                "unit_id": block.unit_id,
                "block_id": block.block_id,
                "kind": block.kind,
                "author": author,
                "recipient_seat_id": block.recipient_seat_id,
                "sub_channel_id": block.sub_channel_id,
                "sub_kind": block.sub_kind,
                "text": text,
            },
        }
        vis = Visibility("audience", seats=frozenset(block.audience_seat_ids))
        self.broadcaster.emit(("channel", block.channel_id), EVENT, data, vis, durable=False)


__all__ = ["EVENT", "BroadcastBlockDrafts"]
