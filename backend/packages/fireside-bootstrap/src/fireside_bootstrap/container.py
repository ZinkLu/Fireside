"""Compose the database, repositories, services, model gateway and infrastructure adapters."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, cast

from fireside_files.blobs import LocalFsBlobStore
from fireside_files.blobs_s3 import S3BlobStore
from fireside_files.probes import PillowImageProbe, SimpleAudioProbe
from fireside_ioc import ApplicationContainer
from fireside_kernel.clock import Clock, SystemClock
from fireside_kernel.errors import ValidationError
from fireside_kernel.events import InProcessEventBus

from fireside_bootstrap import bindings
from fireside_bootstrap.config import FiresideConfig
from fireside_llm.gateway import Gateway, build_gateway
from fireside_llm.secrets import SecretsStore
from fireside_store.database import Database
from fireside_store.orm.session import close_current_session
from fireside_store.orm.transaction import transaction_scope
from fireside_store.process_lock import DatabaseProcessLock
from fireside_store.repositories import Repositories

if TYPE_CHECKING:
    from fireside_agents.host import AgentHost
    from fireside_editor.collab import ManagedDocumentCollab

logger = logging.getLogger(__name__)


class Container(ApplicationContainer):
    """The application that every host serves: the HTTP server and the command line build on it."""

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
        self.repos = Repositories(self.clock)
        self.transaction = transaction_scope
        self._started = False

        self.secrets = SecretsStore(self.home, read_only=read_only)
        self.gateway = cast("Gateway", ov.get(Gateway)) or build_gateway(
            config.llm, repos=self.repos, transaction=transaction_scope, clock=self.clock, secrets=self.secrets
        )
        self.blobs = self._build_blobs(read_only=read_only)
        self.image_probe = PillowImageProbe()
        self.audio_probe = SimpleAudioProbe()

        self._install_bindings()
        for proto, instance in ov.items():
            self.bind_instance(proto, instance)
        logger.info("container constructed home=%s db=%s", self.home, self.db_path)

    def _build_blobs(self, *, read_only: bool) -> LocalFsBlobStore | S3BlobStore:
        """The workspace's single blob backend: local disk, or S3-compatible object storage."""
        root = Path(self.config.storage.blobs_dir or self.home / "blobs")
        if self.config.storage.backend != "s3":
            return LocalFsBlobStore(root, clean_tmp=False, initialize=not read_only)
        s3 = self.config.storage.s3
        fallback = LocalFsBlobStore(root, clean_tmp=False, initialize=False) if s3.fallback_local else None
        return S3BlobStore(
            bucket=s3.bucket or "",
            endpoint_url=s3.endpoint_url,
            region=s3.region,
            prefix=s3.prefix,
            access_key_id=s3.access_key_id,
            secret_access_key=s3.secret_access_key,
            force_path_style=s3.force_path_style,
            public_base_url=s3.public_base_url,
            fallback=fallback,
        )

    def _install_bindings(self) -> None:
        """Install repositories, infrastructure and application services."""
        bindings.install(self, self.repos)
        self._bind_infrastructure()
        self._bind_agents()
        self._bind_authoring()
        self._bind_play()
        self._bind_collab()

    def _bind_infrastructure(self) -> None:
        from fireside_kernel.blobs import BlobStore

        from fireside_access.config import AccessConfig
        from fireside_media.config import MediaConfig
        from fireside_media.probes import AudioProbe, ImageProbe

        self.bind_instance(FiresideConfig, self.config)
        self.bind_instance(AccessConfig, self.config.access)
        self.bind_instance(MediaConfig, self.config.media)
        self.bind_instance(Gateway, self.gateway)
        self.bind_instance(BlobStore, self.blobs)
        self.bind_instance(ImageProbe, self.image_probe)
        self.bind_instance(AudioProbe, self.audio_probe)

    def _bind_agents(self) -> None:
        from fireside_agents.host import AgentHost

        async def agent_host() -> AgentHost:
            from fireside_agents.service.conversations import FiresideConversationStore
            from fireside_agents.service.traces import RepoTraceSink
            from fireside_agents.templates import ConfigTemplateSource

            return AgentHost(
                self.gateway,
                templates=ConfigTemplateSource(self.config.agents),
                traces=await self.load(RepoTraceSink),
                windows=await self.load(FiresideConversationStore),
                config=self.config.agents,
            )

        self.bind_async(AgentHost, agent_host)

    def _bind_authoring(self) -> None:
        from fireside_authoring import offline
        from fireside_authoring.config import AuthoringConfig
        from fireside_authoring.web_search import WebSearch
        from fireside_bootstrap.web_search import HttpWebSearch

        cfg = self.config.authoring
        self.bind_instance(AuthoringConfig, cfg)
        self.bind(WebSearch, lambda: HttpWebSearch(cfg.web_search, self.secrets))
        offline.install()  # Register the authoring responder only for the offline provider.

    def _bind_play(self) -> None:
        from fireside_authoring.avatars import AvatarFiles
        from fireside_media.probes import BundledImages
        from fireside_media.service.avatars import MediaAvatarFiles
        from fireside_play import offline
        from fireside_play.config import PlayConfig
        from fireside_samples.covers import SampleCoverCatalog

        self.bind_instance(PlayConfig, self.config.play)
        self.bind_async(AvatarFiles, lambda: self.load(MediaAvatarFiles))
        sample_covers = SampleCoverCatalog(self.image_probe)
        self.bind_instance(SampleCoverCatalog, sample_covers)
        self.bind_instance(BundledImages, sample_covers)
        offline.install()  # Register GM and seat responders for the offline provider.

    def _bind_collab(self) -> None:
        from fireside_editor.config import CollabConfig

        self.bind_instance(CollabConfig, self.config.collab)

    async def document_rooms(self) -> ManagedDocumentCollab:
        """The configured collaboration adapter and its host lifecycle."""
        from fireside_editor.collab import ManagedDocumentCollab

        return await self.resolve(ManagedDocumentCollab)

    async def agent_host(self) -> AgentHost:
        from fireside_agents.host import AgentHost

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
        """Migrate and bind the database after acquiring the writer lock."""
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
        self._started = True
        # Open collaboration rooms hear the body writes that business transactions commit.
        (await self.document_rooms()).attach(self.bus)
        await close_current_session()
        try:
            await self.gateway.catalog.refresh_availability()
        except Exception:  # noqa: BLE001 - Startup does not depend on successful availability probes.
            logger.warning("model availability refresh failed at startup", exc_info=True)
        logger.info("container started")

    async def shutdown(self) -> None:
        await close_current_session()
        await self.gateway.aclose()
        await self.dispose()
        await self.db.dispose()
        self.process_lock.release()
        self._started = False
        logger.info("container shut down")


__all__ = ["Container"]
