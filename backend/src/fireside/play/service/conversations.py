"""Each AI seat's agent conversation, kept as one active working window.

A seat's conversation is a single row: the messages its agent continues from, the model they were written for and
the watermarks of what the seat has received. A turn loads it before its model calls and saves it in the write that
publishes the turn, so the story events, the floor and the conversation commit or roll back together. Background
compaction overwrites the same row in place; the row never grows into an archive of the uncompacted history, so
loading a seat stays small however long the game runs.
"""

from __future__ import annotations

from fireside_ioc import BaseService
from fireside_kernel.context import write_transaction
from fireside_kernel.repositories import TransactionScope

from fireside.agents.compaction import SessionSnapshot
from fireside.models.ids import SeatId
from fireside.models.play import SeatAgentSession
from fireside.store.repos.games import SeatAgentSessionRepository


class FiresideConversationStore(BaseService):
    """Load, save and compact the active conversation window of an AI seat."""

    seat_agent_sessions: SeatAgentSessionRepository
    transaction: TransactionScope

    async def load(self, seat_id: SeatId) -> SeatAgentSession | None:
        """The seat's conversation as last committed, or None before its first turn."""
        return await self.seat_agent_sessions.get(seat_id)

    async def save(self, session: SeatAgentSession) -> None:
        """Overwrite the seat's conversation inside the write that publishes the turn it ends with.

        The conversation never commits apart from the turn's events and floor changes, so a turn that fails to
        publish leaves the conversation as it was.
        """
        if not write_transaction.get():
            raise RuntimeError("A seat's conversation is saved in the write that publishes its turn.")
        await self.seat_agent_sessions.put(session)

    async def splice(self, seat_id: SeatId, snapshot: SessionSnapshot, compacted_json: str) -> bool:
        """Write a background summary back by compare-and-swap, in one short transaction of its own.

        The summary replaces the snapshot it was written from only while the stored conversation is still written for
        the snapshot's model and still begins with exactly its messages; the turns committed since then follow it
        verbatim. Only the messages change: the watermarks belong to the turns. A stale summary, after a model switch,
        a rewritten history or a deleted seat, is discarded and False returned.
        """
        async with self.transaction():
            current = await self.seat_agent_sessions.get(seat_id)
            if current is None or current.model_id != snapshot.model_id:
                return False
            spliced = snapshot.splice(compacted_json, current.messages_json)
            if spliced is None:
                return False
            await self.seat_agent_sessions.put(current.model_copy(update={"messages_json": spliced}))
            return True


__all__ = ["FiresideConversationStore"]
