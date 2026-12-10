"""The HTTP server's runtime on top of the application container: background work, realtime delivery and throttling."""

from __future__ import annotations

import hashlib
import logging
import math
import time
from collections import defaultdict, deque
from collections.abc import Mapping
from pathlib import Path
from typing import override

from fireside_kernel.events import DomainEvent

from fireside.bootstrap.config import FiresideConfig
from fireside.bootstrap.container import Container
from fireside.server.authoring_replies import ReplyRegistry
from fireside.server.broadcaster import Broadcaster
from fireside.server.frame_mapping import FrameMapper
from fireside.server.game_room import GameRoomRegistry
from fireside.server.problems import RateLimited
from fireside.server.tasks import TaskRunner

logger = logging.getLogger(__name__)


class RateLimiter:
    """Rate-limit recent attempts by source."""

    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def _recent(self, key: str) -> deque[float]:
        now = time.time()
        q = self._hits[key]
        while q and q[0] < now - 60:
            q.popleft()
        return q

    def limited(self, key: str) -> bool:
        """Check the current attempt count."""
        return len(self._recent(key)) >= self.per_minute

    def retry_after(self, key: str) -> int | None:
        """Return the number of seconds until the next allowed attempt."""
        q = self._recent(key)
        if len(q) < self.per_minute:
            return None
        return max(1, math.ceil(q[0] + 60 - time.time()))

    def record(self, key: str) -> None:
        """Record an attempt."""
        self._recent(key).append(time.time())

    def check(self, key: str) -> None:
        wait = self.retry_after(key)
        if wait is not None:
            raise RateLimited(wait)
        self.record(key)


class AuthFailureLimiter:
    """Limit distinct failed credentials in a sliding window."""

    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        # Keep the most recent failure for each credential digest, ordered by time for each source.
        self._failures: dict[str, deque[tuple[float, str]]] = {}

    @staticmethod
    def _digest(credential: str) -> str:
        return hashlib.sha256(credential.encode()).hexdigest()[:16]

    def _recent(self, key: str) -> deque[tuple[float, str]]:
        cutoff = time.time() - 60
        q = self._failures.setdefault(key, deque())
        while q and q[0][0] < cutoff:
            q.popleft()
        return q

    def retry_after(self, key: str, credential: str) -> int | None:
        """Return the number of seconds until the next allowed attempt."""
        q = self._recent(key)
        if len(q) < self.per_minute:
            return None
        digest = self._digest(credential)
        if any(seen == digest for _, seen in q):
            return None
        return max(1, math.ceil(q[0][0] + 60 - time.time()))

    def record(self, key: str, credential: str) -> None:
        """Register the failed credential by digest."""
        q = self._recent(key)
        digest = self._digest(credential)
        for item in [item for item in q if item[1] == digest]:
            q.remove(item)
        q.append((time.time(), digest))


class ServerContainer(Container):
    """The application container plus the components that exist only while the HTTP server runs.

    The server owns its task runner, the broadcaster with its frame mapper, the game rooms, the authoring
    reply registry and the request limiters. They depend on the application container, never the reverse.
    """

    def __init__(self, config: FiresideConfig, *, overrides: Mapping[type, object] | None = None) -> None:
        super().__init__(config, overrides=overrides)
        self.static_dir: Path | None = None

        self.runner = TaskRunner(max_concurrency=config.server.tasks.max_workers)
        realtime = config.server.realtime
        self.broadcaster = Broadcaster(
            ring_size=realtime.ring_size, ring_ttl_s=realtime.ring_ttl_s, coalesce_s=realtime.usage_coalesce_s
        )
        self.broadcaster.mapper = FrameMapper(self.repos, self.broadcaster).map
        # Background replies survive disconnects and remain available for the resumption window.
        self.replies = ReplyRegistry(self.broadcaster, self.runner, keep_s=realtime.ring_ttl_s)
        # The AI runtime of each table in play: one room per game, with its main stage and Director lanes, kept while
        # anyone watches the table.
        self.rooms = GameRoomRegistry(
            self,
            runner=self.runner,
            broadcaster=self.broadcaster,
            bus=self.bus,
            draft_interval_s=realtime.draft_interval_s,
            idle_grace_s=realtime.room_idle_grace_s,
        )
        self.bus.subscribe(DomainEvent, self.broadcaster.on_domain_event)
        self.claim_limiter = RateLimiter(config.server.claim_rate_per_minute)
        self.preview_limiter = RateLimiter(config.server.preview_rate_per_minute)
        self.auth_limiter = AuthFailureLimiter(config.server.auth_rate_per_minute)

    @override
    async def start(self) -> None:
        """Start the application, the event mapper that feeds realtime subscribers and the collaboration rooms.

        The rooms first reconcile the documents an unclean shutdown left with uncompacted update rows, then start
        their periodic sweep.
        """
        await super().start()
        await self.broadcaster.start()
        await (await self.document_rooms()).start()

    @override
    async def shutdown(self) -> None:
        grace_s = self.config.server.tasks.shutdown_grace_s
        # The rooms stop listening and their lanes end first, so no event starts new work while the runner closes.
        await self.rooms.aclose(grace_s)
        await self.runner.shutdown(grace_s)
        # Shutdown barrier: every accepted edit is stored, projected and compacted before the database closes.
        await (await self.document_rooms()).close()
        await self.broadcaster.stop()
        await super().shutdown()


__all__ = ["AuthFailureLimiter", "RateLimiter", "ServerContainer"]
