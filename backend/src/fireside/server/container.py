"""Composition root for the database, services, model gateway and workers."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import time
from collections import defaultdict, deque
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, cast

from fireside_ioc import ApplicationContainer
from fireside_kernel.clock import Clock, SystemClock
from fireside_kernel.errors import DomainError, ErrorCode, ValidationError
from fireside_kernel.events import DomainEvent, InProcessEventBus

from fireside.llm.gateway import Gateway, build_gateway
from fireside.llm.secrets import SecretsStore
from fireside.server import bindings
from fireside.server.authoring_replies import ReplyRegistry
from fireside.server.broadcaster import Broadcaster
from fireside.server.config import FiresideConfig
from fireside.server.frame_mapping import FrameMapper
from fireside.server.game_worker import GameDrafts, GameWorker
from fireside.server.tasks import TaskRunner
from fireside.store.database import Database
from fireside.store.files.blobs import LocalFsBlobStore
from fireside.store.files.probes import PillowImageProbe, SimpleAudioProbe
from fireside.store.orm.session import close_current_session
from fireside.store.orm.transaction import transaction_scope
from fireside.store.process_lock import DatabaseProcessLock
from fireside.store.repositories import SqlRepositories

if TYPE_CHECKING:
    from fireside.agents.host import AgentHost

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

    def record(self, key: str) -> None:
        """Record a failed attempt."""
        self._recent(key).append(time.time())

    def check(self, key: str) -> None:
        if self.limited(key):
            raise DomainError(ErrorCode.E_VALIDATION, "Too many attempts. Retry later.", {"reason": "rate_limited"})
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


class Container(ApplicationContainer):
    def __init__(
        self, config: FiresideConfig, *, overrides: Mapping[type, object] | None = None, read_only: bool = False
    ) -> None:
        super().__init__()
        ov = dict(overrides or {})
        self.config = config
        self.home: Path = config.home_path
        if not read_only:
            self.home.mkdir(parents=True, exist_ok=True)
        self.clock = cast("Clock", ov.get(Clock) or SystemClock())
        self.bus = InProcessEventBus()
        self.db_path = config.storage.db_path or str(self.home / "fireside.db")
        self.db = cast("Database", ov.get(Database) or Database(self.db_path, read_only=read_only))
        self.process_lock = DatabaseProcessLock(self.db.path)
        self.repos = SqlRepositories(self.clock)
        self.transaction = transaction_scope
        self.static_dir: Path | None = None
        self._started = False
        self.provider_settings_lock = asyncio.Lock()

        self.secrets = SecretsStore(self.home, read_only=read_only)
        self.gateway = cast("Gateway", ov.get(Gateway)) or build_gateway(
            config.llm, repos=self.repos, transaction=transaction_scope, clock=self.clock, secrets=self.secrets
        )
        self.blobs = LocalFsBlobStore(
            Path(config.storage.blobs_dir or self.home / "blobs"), clean_tmp=False, initialize=not read_only
        )
        self.image_probe = PillowImageProbe()
        self.audio_probe = SimpleAudioProbe()

        self.runner = TaskRunner(max_concurrency=config.server.tasks.max_workers)
        realtime = config.server.realtime
        self.broadcaster = Broadcaster(
            ring_size=realtime.ring_size, ring_ttl_s=realtime.ring_ttl_s, coalesce_s=realtime.usage_coalesce_s
        )
        self.broadcaster.mapper = FrameMapper(self.repos, self.broadcaster).map
        # Background replies survive disconnects and remain available for the resumption window.
        self.replies = ReplyRegistry(self.broadcaster, keep_s=realtime.ring_ttl_s)
        # A single worker processes pending AI input for each game.
        self.games = GameWorker(self, GameDrafts(self.broadcaster, interval_s=realtime.draft_interval_s))
        self.bus.subscribe(DomainEvent, self.broadcaster.on_domain_event)
        self.claim_limiter = RateLimiter(config.server.claim_rate_per_minute)
        self.auth_limiter = AuthFailureLimiter(config.server.auth_rate_per_minute)

        self._install_bindings()
        for proto, instance in ov.items():
            self.bind_instance(proto, instance)
        logger.info("container constructed home=%s db=%s", self.home, self.db_path)

    def _install_bindings(self) -> None:
        """Install repositories, infrastructure and application services."""
        bindings.install(self, self.repos)
        self._bind_infrastructure()
        self._bind_agents()
        self._bind_authoring()
        self._bind_play()

    def _bind_infrastructure(self) -> None:
        from fireside_kernel.blobs import BlobStore

        from fireside.access.config import AccessConfig
        from fireside.media.config import MediaConfig
        from fireside.media.probes import AudioProbe, ImageProbe

        self.bind_instance(FiresideConfig, self.config)
        self.bind_instance(AccessConfig, self.config.access)
        self.bind_instance(MediaConfig, self.config.media)
        self.bind_instance(Gateway, self.gateway)
        self.bind_instance(BlobStore, self.blobs)
        self.bind_instance(ImageProbe, self.image_probe)
        self.bind_instance(AudioProbe, self.audio_probe)

    def _bind_agents(self) -> None:
        from fireside.agents.host import AgentHost

        async def agent_host() -> AgentHost:
            from fireside.agents.service.templates import RepoTemplateSource
            from fireside.agents.service.traces import RepoTraceSink

            return AgentHost(
                self.gateway,
                templates=await self.load(RepoTemplateSource),
                traces=await self.load(RepoTraceSink),
                config=self.config.agents,
            )

        self.bind_async(AgentHost, agent_host)

    def _bind_authoring(self) -> None:
        from fireside.authoring import offline
        from fireside.authoring.config import AuthoringConfig
        from fireside.authoring.web_search import WebSearch
        from fireside.server.authoring_search import HttpWebSearch

        cfg = self.config.authoring
        self.bind_instance(AuthoringConfig, cfg)
        self.bind(WebSearch, lambda: HttpWebSearch(cfg.web_search, self.secrets))
        offline.install()  # Register the authoring responder only for the offline provider.

    def _bind_play(self) -> None:
        from fireside.media.service.avatars import MediaAvatarFiles
        from fireside.module.avatars import AvatarFiles
        from fireside.play import offline
        from fireside.play.config import PlayConfig

        self.bind_instance(PlayConfig, self.config.play)
        self.bind_async(AvatarFiles, lambda: self.load(MediaAvatarFiles))
        offline.install()  # Register GM and seat responders for the offline provider.

    async def agent_host(self) -> AgentHost:
        from fireside.agents.host import AgentHost

        return await self.resolve(AgentHost)

    async def start(self) -> None:
        if self._started:
            return
        if self.db.read_only:
            self.db.bind(bus=self.bus, clock=self.clock)
            self._started = True
            return
        await asyncio.to_thread(self.process_lock.acquire)
        try:
            await self._start_locked()
        except BaseException:
            await self.db.dispose()
            self.process_lock.release()
            raise

    async def _start_locked(self) -> None:
        """Bind the database and start the event mapper after acquiring the writer lock."""
        if self._started:
            return
        await asyncio.to_thread(self.blobs.clear_tmp)
        if self.config.storage.auto_migrate:
            report = await self.db.migrate()
            if report.applied:
                logger.info("database migrated: %s (backup=%s)", report.applied, report.backup)
        else:
            # Refuse startup against an unmigrated database when automatic migrations are disabled.
            pending = await asyncio.to_thread(self.db.pending)
            if pending:
                raise ValidationError(
                    "Run fireside db migrate or enable automatic migration",
                    {"pending": pending},
                )
        self.db.bind(bus=self.bus, clock=self.clock)
        await self.broadcaster.start()
        self._started = True
        await close_current_session()
        try:
            await self.gateway.catalog.refresh_availability()
        except Exception:  # noqa: BLE001 - Startup does not depend on successful availability probes.
            logger.warning("model availability refresh failed at startup", exc_info=True)
        logger.info("container started")

    async def shutdown(self) -> None:
        await self.runner.shutdown(self.config.server.tasks.shutdown_grace_s)
        await self.broadcaster.stop()
        await close_current_session()
        self.gateway.close()
        await self.dispose()
        await self.db.dispose()
        self.process_lock.release()
        self._started = False
        logger.info("container shut down")


__all__ = ["Container", "RateLimiter"]
