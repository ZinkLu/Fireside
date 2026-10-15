"""组合根（15-server.md §4.1）：``Container`` 是 IoC 容器（``fireside_ioc.ApplicationContainer``）的应用层扩展。

照 puzle-script-agent 的做法：``fireside_ioc`` 只给机制，这里决定"哪个端口由哪个实现提供"。

- 构造（``__init__``）是同步的、不碰数据库：建基础设施对象（数据库、网关、文件存储、任务、推送），
  并把全部端口绑定到实现（仓储由 ``fireside_store.bindings`` 绑定）；实现一律在绑定工厂里局部 import。
- Service 按需由容器构造并缓存（``await c.load(XService)``，路由经 ``fireside_server.deps`` 注入）。
- ``await start()`` 迁移并绑定数据库、启动推送工作任务、做启动恢复。
- ``overrides``：``{类型: 实例}``，在缺省绑定之后覆盖（测试替身）。
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict, deque
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, cast

from fireside_ioc import ApplicationContainer, BaseService
from fireside_kernel.clock import Clock, SystemClock
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.events import ActCommitted, ActOpened, DomainEvent, EventAppended, InProcessEventBus
from fireside_kernel.ids import ActId, ChannelId, EventId, GenerationId, ImportId, SeatId
from fireside_llm import CallContext, Gateway, SecretsStore, build_gateway
from fireside_mediagen import build_media_gateway
from fireside_rehearsal.domain.model import ActRecord, Direction
from fireside_rehearsal.domain.ports import ActRecordRepository
from fireside_rehearsal.domain.rules import empty_summary
from fireside_store import Database, SqlRepositories, bindings, close_current_session, transaction_scope
from fireside_store.files.artifacts import LocalArtifactStore
from fireside_store.files.blobs import LocalFsBlobStore
from fireside_store.files.probes import PillowImageProbe, SimpleAudioProbe
from fireside_store.process_lock import DatabaseProcessLock
from fireside_store.repos.caches import SqlCacheStore
from fireside_world.domain.predicates import PredicateRegistry, PredicateSpec

from fireside_server.adapters import LlmActionClassifier, LlmModalRewriter, LlmOocClassifier
from fireside_server.authoring_replies import ReplyRegistry
from fireside_server.block_drafts import BroadcastBlockDrafts
from fireside_server.broadcaster import Broadcaster
from fireside_server.config import FiresideConfig
from fireside_server.frame_mapping import FrameMapper
from fireside_server.tasks import TaskRunner

if TYPE_CHECKING:
    from fireside_agents import AgentHost
    from fireside_import.application import ImporterRegistry
    from fireside_import.domain.ports import PdfTextExtractor
    from fireside_media.application.common import MediaCommonService
    from fireside_memory.application import HydrationService
    from fireside_rehearsal.application import AdvanceExecutor, RunCoordinator, RunExecutor

logger = logging.getLogger(__name__)


def _allow_harness_models(gateway: Gateway) -> None:
    """外部 harness 自己解析的模型 id（``kimi:…`` / ``opencode:…``）登记给目录：设置页能填、
    预算按 harness 的窗口算；登记了 models.dev 来源的命名空间按那里的价格与窗口。"""
    from fireside_agents.loops import KNOWN_LOOPS

    for info in KNOWN_LOOPS.values():
        if info.model_namespace is not None and info.context_window is not None:
            gateway.catalog.allow_external(
                info.model_namespace, context_window=info.context_window, source=info.model_source
            )


class RateLimiter:
    """邀请领取的简单限速（每 IP 每分钟 N 次，内存计数；单事件循环，无需加锁）。"""

    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.time()
        q = self._hits[key]
        while q and q[0] < now - 60:
            q.popleft()
        if len(q) >= self.per_minute:
            raise DomainError(ErrorCode.E_VALIDATION, "尝试太频繁，请稍后再试", {"reason": "rate_limited"})
        q.append(now)


class ImportActRecordWriter(BaseService):
    """剧本导入写幕内容（``ActRecordWriter`` 端口；ActRecord 属 rehearsal，import 包不 import rehearsal）。"""

    act_records: ActRecordRepository

    async def write(self, act_id: ActId, *, direction_text: str, present_seat_ids: Sequence[SeatId]) -> None:
        await self.act_records.save(
            ActRecord(
                act_id=act_id,
                kind="rehearsal",
                direction=Direction(text=direction_text, granularity="scene"),
                present_seat_ids=tuple(present_seat_ids),
                summary=empty_summary(),
            )
        )


class Container(ApplicationContainer):
    def __init__(self, config: FiresideConfig, *, overrides: Mapping[type, object] | None = None) -> None:
        super().__init__()
        ov = dict(overrides or {})
        self.config = config
        self.home: Path = config.home_path
        self.home.mkdir(parents=True, exist_ok=True)
        self.clock = cast("Clock", ov.get(Clock) or SystemClock())
        self.bus = InProcessEventBus()
        self.db_path = config.storage.db_path or str(self.home / "fireside.db")
        self.db = cast("Database", ov.get(Database) or Database(self.db_path))
        self.process_lock = DatabaseProcessLock(self.db.path)
        self.repos = SqlRepositories(self.clock)
        self.transaction = transaction_scope
        self.static_dir: Path | None = None
        self._started = False
        self.provider_settings_lock = asyncio.Lock()

        # ---- 网关（INV-9：同一张账本）
        self.secrets = SecretsStore(self.home)
        self.gateway = cast("Gateway", ov.get(Gateway)) or build_gateway(
            config.llm, repos=self.repos, transaction=transaction_scope, clock=self.clock, secrets=self.secrets
        )
        _allow_harness_models(self.gateway)
        self.media_gateway = build_media_gateway(
            config.mediagen, repos=self.repos, transaction=transaction_scope, clock=self.clock, secrets=self.secrets
        )

        # ---- 存储与基础适配器
        self.blobs = LocalFsBlobStore(Path(config.storage.blobs_dir or self.home / "blobs"), clean_tmp=False)
        self.image_probe = PillowImageProbe()
        self.audio_probe = SimpleAudioProbe()
        self.cache_store = SqlCacheStore(transaction_scope, table="auto")
        self.derived_cache = SqlCacheStore(transaction_scope, table="derived_cache")
        self.artifacts = LocalArtifactStore(Path(config.export.exports_dir or self.home / "exports"))
        self.publications = LocalArtifactStore(self.home / "publications")
        self.import_files = LocalArtifactStore(Path(config.import_.imports_dir or self.home / "imports"))
        self.registry = PredicateRegistry(
            PredicateSpec(p.name, p.label_zh, p.single_valued, p.object_kind) for p in config.world.extra_predicates
        )
        self.action_classifier = LlmActionClassifier(self.gateway)
        self.ooc_classifier = LlmOocClassifier(self.gateway)
        self.modal_rewriter = LlmModalRewriter(self.gateway)
        self.pdf_extractor: PdfTextExtractor | None = None
        if config.import_.allow_pdf:
            from fireside_import.pdf import PypdfTextExtractor

            self.pdf_extractor = PypdfTextExtractor()

        # ---- 任务与推送
        self.runner = TaskRunner(max_concurrency=config.server.tasks.max_workers)
        # 稿纸配音：每个剧本至多一个配音任务；任务在跑时新排队的由它接着做（_voice_dirty 防丢）
        self._voice_workers: set[ChannelId] = set()
        self._voice_dirty: set[ChannelId] = set()
        self._voice_auto_pending: dict[ChannelId, list[EventId]] = {}
        realtime = config.server.realtime
        self.broadcaster = Broadcaster(
            ring_size=realtime.ring_size, ring_ttl_s=realtime.ring_ttl_s, coalesce_s=realtime.usage_coalesce_s
        )
        self.broadcaster.mapper = FrameMapper(self.repos, self.broadcaster, self._media_common).map
        # 创作助手回复在后台跑，断线不打断；状态在内存里保留与续传缓冲一样久
        self.replies = ReplyRegistry(self.broadcaster, keep_s=realtime.ring_ttl_s)
        # 模型边写边显示的稿纸块：节流后直接推送，不经领域事件（不落库、不进续传缓冲）
        self.block_drafts = BroadcastBlockDrafts(self.broadcaster, interval_s=realtime.draft_interval_s)
        self.bus.subscribe(DomainEvent, self.broadcaster.on_domain_event)
        self.bus.subscribe(ActOpened, self._on_act_opened)
        self.bus.subscribe(EventAppended, self._on_event_appended)
        self.claim_limiter = RateLimiter(config.server.claim_rate_per_minute)

        self._install_bindings()
        for proto, instance in ov.items():
            self.bind_instance(proto, instance)
        logger.info("container constructed home=%s db=%s", self.home, self.db_path)

    # -------------------------------------------------------------- 绑定
    async def _media_common(self) -> MediaCommonService:
        from fireside_media.application.common import MediaCommonService

        return await self.load(MediaCommonService)

    def _install_bindings(self) -> None:
        """端口 → 实现。仓储与内核端口交给 store；其余在这里，实现一律局部 import。"""
        bindings.install(self, self.repos)
        self._bind_infrastructure()
        self._bind_memory()
        self._bind_rehearsal()
        self._bind_transfer()
        self._bind_theme()
        self._bind_authoring()

    def _bind_infrastructure(self) -> None:
        from fireside_access.config import AccessConfig
        from fireside_kernel.blobs import BlobStore
        from fireside_media.config import MediaConfig
        from fireside_media.domain.ports import AudioProbe, ImageProbe, MediaGateway, MediaQuoteEstimator, TextGateway

        self.bind_instance(FiresideConfig, self.config)
        self.bind_instance(AccessConfig, self.config.access)
        self.bind_instance(MediaConfig, self.config.media)
        self.bind_instance(Gateway, self.gateway)
        self.bind_instance(TextGateway, self.gateway)
        self.bind_instance(MediaGateway, self.media_gateway)
        self.bind_instance(MediaQuoteEstimator, self.media_gateway)
        self.bind_instance(BlobStore, self.blobs)
        self.bind_instance(ImageProbe, self.image_probe)
        self.bind_instance(AudioProbe, self.audio_probe)
        self.bind_instance(PredicateRegistry, self.registry)

    def _bind_memory(self) -> None:
        from fireside_memory.application.llm_adapters import (
            GatewayCompactor,
            GatewayDistiller,
            GatewayEmbedder,
            GatewayMonologuer,
            GatewayTokenCounter,
        )
        from fireside_memory.config import MemoryConfig
        from fireside_memory.domain.ports import CacheStore, Compactor, Distiller, Embedder, Monologuer, TokenCounter

        cfg = self.config.memory
        self.bind_instance(MemoryConfig, cfg)
        self.bind_instance(CacheStore, self.cache_store)
        self.bind(Distiller, lambda: GatewayDistiller(self.gateway, cfg))
        self.bind(Monologuer, lambda: GatewayMonologuer(self.gateway, cfg))
        self.bind(Compactor, lambda: GatewayCompactor(self.gateway, cfg))
        self.bind(Embedder, lambda: GatewayEmbedder(self.gateway, cfg))
        self.bind(TokenCounter, lambda: GatewayTokenCounter(self.gateway))

    def _bind_rehearsal(self) -> None:
        from fireside_agents import AgentHost
        from fireside_agents.harness import BUILTIN_SKILLS
        from fireside_curation.domain.ports import Retrieval, SemanticConflictJudge
        from fireside_rehearsal.agents.hosted import (
            HostedActorAgent,
            HostedDirectionAssistant,
            HostedDirectorAgent,
            HostedDriverAgent,
            HostedNarratorAgent,
            HostedSummaryAgent,
        )
        from fireside_rehearsal.application.quote import AgentModels
        from fireside_rehearsal.config import RehearsalConfig
        from fireside_rehearsal.domain.ports import (
            ActOpenedHook,
            ActorAgent,
            BlockDraftSink,
            DirectionAssistant,
            DirectorAgent,
            DriverAgent,
            NarratorAgent,
            PostSummaryHook,
            SummaryAgent,
        )

        from fireside_server.adapters import LexicalRetrieval, LlmSemanticJudge

        async def agent_host() -> AgentHost:
            from fireside_agents.application import RepoProfileSource, RepoTemplateSource, RepoTraceSink

            return AgentHost(
                self.gateway,
                profiles=await self.load(RepoProfileSource),
                templates=await self.load(RepoTemplateSource),
                traces=await self.load(RepoTraceSink),
                config=self.config.agents,
                skill_roots=(BUILTIN_SKILLS, self.home / "skills"),  # 用户技能覆盖同名的内置技能
            )

        self.bind_instance(RehearsalConfig, self.config.rehearsal)
        self.bind_async(AgentHost, agent_host)
        self.bind_async(AgentModels, lambda: self.resolve(AgentHost))
        self.bind(Retrieval, lambda: LexicalRetrieval(self.repos.facts))
        self.bind(SemanticConflictJudge, lambda: LlmSemanticJudge(self.gateway))
        self.bind_instance(PostSummaryHook, self._post_act_reminders)
        self.bind_instance(ActOpenedHook, self._pre_act_reminders)
        self.bind_async(ActorAgent, lambda: self.load(HostedActorAgent))
        self.bind_instance(BlockDraftSink, self.block_drafts)
        self.bind_async(DirectorAgent, lambda: self.load(HostedDirectorAgent))
        self.bind_async(NarratorAgent, lambda: self.load(HostedNarratorAgent))
        self.bind_async(SummaryAgent, lambda: self.load(HostedSummaryAgent))
        self.bind_async(DirectionAssistant, lambda: self.load(HostedDirectionAssistant))
        self.bind_async(DriverAgent, lambda: self.load(HostedDriverAgent))

    def _bind_transfer(self) -> None:
        from fireside_channel.domain.ports import ActCastProvider, EntityProbe
        from fireside_export.application.registry import RendererRegistry
        from fireside_export.domain.ports import ArtifactStore, BlobReader
        from fireside_export.domain.publication_ports import PublicationArtifactStore, WorkInstaller
        from fireside_export.schema import ExchangeSchemaValidator
        from fireside_import.application.llm_extractor import LlmExtractor
        from fireside_import.config import ImportConfig
        from fireside_import.domain.ports import ActRecordWriter, ExchangeSchema, Extractor
        from fireside_rehearsal.application import RepoCastProvider, RepoEntityProbe

        from fireside_server.publications import SnapshotWorkInstaller

        self.bind_instance(ArtifactStore, self.artifacts)
        self.bind_instance(BlobReader, self.blobs)
        self.bind_instance(PublicationArtifactStore, self.publications)
        self.bind_async(WorkInstaller, lambda: self.load(SnapshotWorkInstaller))
        self.bind(
            RendererRegistry,
            lambda: RendererRegistry.default(blobs=self.blobs, load_entry_points=self.config.export.load_entry_points),
        )
        self.bind(ExchangeSchema, ExchangeSchemaValidator)
        self.bind(Extractor, lambda: LlmExtractor(self.gateway))
        self.bind_instance(ImportConfig, self.config.import_)
        self.bind_async(ActRecordWriter, lambda: self.load(ImportActRecordWriter))
        self.bind_async(ActCastProvider, lambda: self.load(RepoCastProvider))
        self.bind_async(EntityProbe, lambda: self.load(RepoEntityProbe))

    def _bind_theme(self) -> None:
        from fireside_theme.domain.ports import ThemeContextSource

        from fireside_server.theme_context import StoryThemeContextSource

        self.bind_async(ThemeContextSource, lambda: self.load(StoryThemeContextSource))

    def _bind_authoring(self) -> None:
        from fireside_authoring import offline
        from fireside_authoring.config import AuthoringConfig
        from fireside_authoring.domain.ports import WebSearch

        from fireside_server.authoring_search import HttpWebSearch

        cfg = self.config.authoring
        self.bind_instance(AuthoringConfig, cfg)
        self.bind(WebSearch, lambda: HttpWebSearch(cfg.web_search, self.secrets))
        offline.install()  # 离线 test 模型的创作应答：只作用于 test 提供方

    # -------------------------------------------------------------- 常用组件（启动后可用）
    async def agent_host(self) -> AgentHost:
        from fireside_agents import AgentHost

        return await self.resolve(AgentHost)

    async def hydration(self) -> HydrationService:
        from fireside_memory.application import HydrationService

        return await self.load(HydrationService)

    async def run_executor(self) -> RunExecutor:
        from fireside_rehearsal.application import RunExecutor

        return await self.load(RunExecutor)

    async def advance_executor(self) -> AdvanceExecutor:
        from fireside_rehearsal.application import AdvanceExecutor

        return await self.load(AdvanceExecutor)

    async def coordinator(self) -> RunCoordinator:
        from fireside_rehearsal.application import RunCoordinator

        return await self.load(RunCoordinator)

    async def importers(self) -> ImporterRegistry:
        from fireside_import.application import ImporterRegistry

        return await self.load(ImporterRegistry)

    # -------------------------------------------------------------- 启停
    async def start(self) -> None:
        if self._started:
            return
        await asyncio.to_thread(self.process_lock.acquire)
        try:
            await self._start_locked()
        except BaseException:
            await self.db.dispose()
            self.process_lock.release()
            raise

    async def _start_locked(self) -> None:
        """迁移、绑定数据库、启动推送工作任务、启动恢复、探测本地模型端点。幂等。"""
        if self._started:
            return
        await asyncio.to_thread(self.blobs.clear_tmp)
        if self.config.storage.auto_migrate:
            report = await self.db.migrate()
            if report.applied:
                logger.info("database migrated: %s (backup=%s)", report.applied, report.backup)
        self.db.bind(bus=self.bus, clock=self.clock)
        if self.config.theme.seed_builtin_templates:
            from fireside_theme.application import ThemeService

            async with transaction_scope():
                await (await self.load(ThemeService)).seed_templates()
        await self.broadcaster.start()
        self._started = True
        await self.recover()
        await close_current_session()
        for catalog in (self.gateway.catalog, self.media_gateway.catalog):
            try:
                await catalog.refresh_availability()
            except Exception:  # noqa: BLE001 - 探测失败不影响启动
                logger.warning("model availability refresh failed at startup", exc_info=True)
        logger.info("container started")

    async def shutdown(self) -> None:
        await self.runner.shutdown(self.config.server.tasks.shutdown_grace_s)
        await self.broadcaster.stop()
        await close_current_session()
        self.gateway.close()
        try:
            await self.media_gateway.aclose()
        except Exception:  # noqa: BLE001
            logger.debug("media gateway close failed", exc_info=True)
        await self.dispose()
        await self.db.dispose()
        self.process_lock.release()
        self._started = False
        logger.info("container shut down")

    async def recover(self) -> dict[str, Sequence[str]]:
        """启动恢复（AC-STO-06）：run 回滚 + E_INTERRUPTED；导出 / 导入 / 素材作业标记失败或续跑。"""
        from fireside_export.application import ExportService
        from fireside_import.application import ImportRunnerService
        from fireside_media.application import GenerationService, VoiceLineService
        from fireside_rehearsal.application import RunService

        report: dict[str, Sequence[str]] = {}
        async with transaction_scope():
            report["runs"] = list(await (await self.load(RunService)).recover_interrupted())
        try:
            async with transaction_scope():
                report["generations"] = list(await (await self.load(GenerationService)).recover_interrupted())
        except Exception:  # noqa: BLE001
            logger.warning("media recovery failed", exc_info=True)
        try:
            async with transaction_scope():
                report["voice_lines"] = list(await (await self.load(VoiceLineService)).recover_interrupted())
        except Exception:  # noqa: BLE001
            logger.warning("voice line recovery failed", exc_info=True)
        try:
            async with transaction_scope():
                report["exports"] = list(await (await self.load(ExportService)).interrupt_unfinished())
        except Exception:  # noqa: BLE001
            logger.warning("export recovery failed", exc_info=True)
        try:
            resumable = list(await (await self.load(ImportRunnerService)).jobs_to_resume())
            report["imports"] = resumable
            for job_id in resumable:
                job = await self.repos.imports.get_job(job_id)
                if job is not None:
                    self.submit_import(job_id, job.kind)
        except Exception:  # noqa: BLE001
            logger.warning("import recovery failed", exc_info=True)
        if any(report.values()):
            logger.warning("startup recovery report: %s", report)
        return report

    # -------------------------------------------------------------- 钩子
    async def _pre_act_reminders(self, act_id: ActId) -> None:
        from fireside_server.composition import CompositionService

        async with transaction_scope():
            await (await self.load(CompositionService)).pre_act_reminders_safe(act_id)

    async def _post_act_reminders(self, act_id: ActId) -> None:
        from fireside_insight.application import ReminderService

        try:
            async with transaction_scope():
                await (await self.load(ReminderService)).post_act_reminders(act_id, config=self.config.insight)
        except Exception:  # noqa: BLE001
            logger.warning("post-act reminders failed for %s", act_id, exc_info=True)

    def _on_act_opened(self, evt: ActOpened) -> None:
        """整理草稿（D-014）：订阅 ActOpened(reason=tidy) 建 ActRecord；与读取竞争时 ensure_record 兜底。"""
        if evt.reason != "tidy":
            return

        async def job() -> None:
            from fireside_rehearsal.application import ActService

            try:
                async with transaction_scope():
                    await (await self.load(ActService)).ensure_record(evt.act_id)
            except Exception:  # noqa: BLE001
                logger.debug("tidy record creation deferred for %s", evt.act_id, exc_info=True)

        self.runner.submit("tidy-record", job, ref_type="act", ref_id=f"tidy:{evt.act_id}")

    def after_commit(self, act_id: ActId) -> None:
        """定稿后预热该幕各段蒸馏（只读路径；缓存写入走 CacheStore 自己的短事务）。"""
        if not self.config.memory.prewarm:
            return

        async def job() -> int:
            act = await self.repos.acts.get(act_id)
            if act is None:
                return 0
            channel = await self.repos.channels.get(act.channel_id)
            if channel is None:
                return 0
            hydration = await self.hydration()
            return await hydration.prewarm(
                act_id,
                CallContext(
                    world_id=channel.world_id, channel_id=act.channel_id, branch_id=act.branch_id, act_id=act_id
                ),
            )

        self.runner.submit("prewarm", job, ref_type="act", ref_id=f"prewarm:{act_id}")

    def submit_generation(self, job_id: GenerationId) -> None:
        async def job() -> object:
            from fireside_media.application import GenerationService

            return await (await self.load(GenerationService)).run_generation(job_id=job_id)

        self.runner.submit("generation", job, ref_type="generation", ref_id=job_id)

    def submit_voice_lines(self, channel_id: ChannelId) -> None:
        """启动这个剧本的配音任务：逐条配完排队中的记录。已有任务在跑时只做标记，由它接着配新排的。"""
        if channel_id in self._voice_workers:
            self._voice_dirty.add(channel_id)
            return
        self._voice_workers.add(channel_id)

        async def job() -> int:
            from fireside_media.application import VoiceLineService

            done = 0
            try:
                lines = await self.load(VoiceLineService)
                while True:
                    while await lines.run_next(channel_id):
                        done += 1
                    if channel_id not in self._voice_dirty:
                        return done
                    self._voice_dirty.discard(channel_id)
            finally:
                # 与上面最后一次"队列已空"判断之间没有 await：之后排队的会另起任务
                self._voice_workers.discard(channel_id)
                self._voice_dirty.discard(channel_id)
                logger.info("voice worker finished channel=%s lines=%d", channel_id, done)

        self.runner.submit("voice", job, ref_type="channel", ref_id=f"voice:{channel_id}")

    def _on_event_appended(self, evt: EventAppended) -> None:
        """自动配音（剧本设置 ``voice.auto``）：新的旁白、台词与动作落到稿纸后排队配音。同剧本的新记录攒成一批处理。"""
        from fireside_media.domain.voice import VOICED_EVENT_KINDS

        if evt.kind not in VOICED_EVENT_KINDS:
            return
        pending = self._voice_auto_pending.setdefault(evt.channel_id, [])
        pending.append(evt.event_id)
        if len(pending) > 1:  # 已有一次批处理在路上
            return
        channel_id = evt.channel_id

        async def job() -> int:
            from fireside_media.application import VoiceLineService

            event_ids = self._voice_auto_pending.pop(channel_id, [])
            channel = await self.repos.channels.get(channel_id)
            if channel is None or not channel.settings.voice.auto or not event_ids:
                return 0
            try:
                async with transaction_scope():
                    result = await (await self.load(VoiceLineService)).enqueue(
                        channel_id,
                        event_ids=event_ids,
                        mode="missing",
                        generation_enabled=self.config.policy.media_generation_enabled,
                    )
            except DomainError as exc:
                logger.warning("auto voice skipped channel=%s: %s %s", channel_id, exc.code, exc.message)
                return 0
            if result.queued:
                self.submit_voice_lines(channel_id)
            return len(result.queued)

        self.runner.submit("voice-auto", job, ref_type="channel", ref_id=f"voice-auto:{channel_id}")

    def submit_import(self, job_id: ImportId, kind: str) -> None:
        async def job() -> object:
            from fireside_import.application import ImportRunnerService

            importer = (await self.importers()).get(kind)
            return await (await self.load(ImportRunnerService)).continue_import(job_id, importer)

        self.runner.submit("import", job, ref_type="import", ref_id=job_id)


__all__ = ["ActCommitted", "Container", "ImportActRecordWriter"]
