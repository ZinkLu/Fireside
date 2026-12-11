"""Persistence of the built-in agent’s active conversation window."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from functools import partial

from fireside_ioc import BaseService
from fireside_kernel.context import write_transaction
from fireside_kernel.repositories import TransactionScope

from fireside_agents.compaction import SessionSnapshot
from fireside_models.agents import ConversationWindow
from fireside_models.ids import SeatId
from fireside_store.repos.games import ConversationWindowRepository


class FiresideConversationStore(BaseService):
    """Load, save and compact the active conversation window of an AI seat."""

    conversation_windows: ConversationWindowRepository
    transaction: TransactionScope

    async def load(self, key: str) -> ConversationWindow | None:
        """The seat's conversation as last committed, or None before its first turn."""
        return await self.conversation_windows.get(SeatId(key))

    async def save(
        self,
        key: str,
        window: ConversationWindow,
        *,
        previous: ConversationWindow | None,
        after_commit: Callable[[ConversationWindow], Awaitable[None]] | None = None,
    ) -> ConversationWindow:
        """Save a turn against the conversation it loaded, preserving any intervening background summary.

        The conversation never commits apart from the turn's events and floor changes, so a turn that fails to
        publish leaves the conversation as it was. The write transaction serializes this read and replacement with
        the summary's splice: when the stored window changed, replace the turn's original prefix with that window
        and keep the turn's new messages after it. Return the reconciled conversation, as committed.
        """
        if not write_transaction.get():
            raise RuntimeError("A seat's conversation is saved in the write that publishes its turn.")
        if previous is not None and previous.model_id == window.model_id:
            current = await self.conversation_windows.get(SeatId(key))
            if (
                current is not None
                and current.model_id == window.model_id
                and current.messages_json != previous.messages_json
            ):
                snapshot = SessionSnapshot.of(previous.model_id, previous.messages_json)
                reconciled = snapshot.splice(current.messages_json, window.messages_json)
                # A rewritten prefix belongs to the new window. Only an append can inherit the stored summary.
                if reconciled is not None:
                    window = window.model_copy(update={"messages_json": reconciled})
        await self.conversation_windows.put(SeatId(key), window)
        if after_commit is not None:
            self.conversation_windows.after_commit(partial(after_commit, window))
        return window

    async def splice(self, key: str, snapshot: SessionSnapshot, compacted_json: str) -> bool:
        """Write a background summary back by compare-and-swap, in one short transaction of its own.

        The summary replaces the snapshot it was written from only while the stored conversation is still written for
        the snapshot's model and still begins with exactly its messages; the turns committed since then follow it
        verbatim. Only the messages change: the watermarks belong to the turns. A stale summary, after a model switch,
        a rewritten history or a deleted seat, is discarded and False returned.
        """
        async with self.transaction():
            current = await self.conversation_windows.get(SeatId(key))
            if current is None or current.model_id != snapshot.model_id:
                return False
            spliced = snapshot.splice(compacted_json, current.messages_json)
            if spliced is None:
                return False
            await self.conversation_windows.put(SeatId(key), current.model_copy(update={"messages_json": spliced}))
            return True


__all__ = ["FiresideConversationStore"]
