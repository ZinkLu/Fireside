"""组合根（15-server.md §4.1）：构造顺序固定，测试可经 ``overrides`` 替换任一层。不引入 DI 框架（A11）。

- 构造（``__init__``）是同步的、不碰数据库；``await start()`` 迁移并绑定数据库、启动推送工作任务、做启动恢复；
- 仓储是进程级单例 ``SqlRepositories``，事务边界用 ``fireside_store.transaction_scope``（D-056）；
- 后台任务一律交给 ``TaskRunner``（asyncio 任务）。
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict, deque
from collections.abc import Sequence
from functools import partial
from pathlib import Path
from typing import Any

import fireside_export as exp
import fireside_import as imp
import fireside_insight as ins
import fireside_media as med
from fireside_agents import AgentHost
from fireside_agents.application.profiles import RepoProfileSource, RepoTraceSink
from fireside_agents.application.templates import RepoTemplateSource
from fireside_agents.harness import BUILTIN_SKILLS
from fireside_kernel.clock import Clock, SystemClock
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.events import ActCommitted, ActOpened, DomainEvent, InProcessEventBus
from fireside_llm import CallContext, SecretsStore, build_gateway
from fireside_mediagen import build_media_gateway
from fireside_memory import HydrationService
from fireside_rehearsal.agents.hosted import (
    HostedActorAgent,
    HostedDirectionAssistant,
    HostedDirectorAgent,
    HostedDriverAgent,
    HostedNarratorAgent,
    HostedSummaryAgent,
)
from fireside_rehearsal.application.acts import ensure_record
from fireside_rehearsal.application.advance import AdvanceExecutor
from fireside_rehearsal.application.cast import RepoCastProvider, RepoEntityProbe
from fireside_rehearsal.application.runs import Agents, RunCoordinator, RunExecutor, recover_interrupted
from fireside_rehearsal.domain.model import ActRecord, Direction
from fireside_rehearsal.domain.rules import empty_summary
from fireside_store import Database, SqlRepositories, transaction_scope
from fireside_store.files.artifacts import LocalArtifactStore
from fireside_store.files.blobs import LocalFsBlobStore
from fireside_store.files.probes import PillowImageProbe, SimpleAudioProbe
from fireside_store.repos.caches import SqlCacheStore
from fireside_world.domain.predicates import PredicateRegistry, PredicateSpec

from fireside_server.adapters import (
    LexicalRetrieval,
    LlmActionClassifier,
    LlmModalRewriter,
    LlmOocClassifier,
    LlmSemanticJudge,
)
from fireside_server.config import FiresideConfig
from fireside_server.sse import Broadcaster
from fireside_server.sse_mapping import SseMapper
from fireside_server.tasks import TaskRunner

logger = logging.getLogger(__name__)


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


class _ActRecordWriter:
    """剧本导入写幕内容（ActRecord 属 rehearsal；import 包不 import rehearsal）。"""

    def __init__(self, repos: SqlRepositories) -> None:
        self.repos = repos

    async def write(self, act_id: str, *, direction_text: str, present_seat_ids: Sequence[str]) -> None:
        await self.repos.act_records.save(
            ActRecord(
                act_id=act_id,
                kind="rehearsal",
                direction=Direction(text=direction_text, granularity="scene"),
                present_seat_ids=tuple(present_seat_ids),
                summary=empty_summary(),
            )
        )


class Container:
    def __init__(self, config: FiresideConfig, *, overrides: dict[str, Any] | None = None) -> None:
        ov = overrides or {}
        self.config = config
        self.home: Path = config.home_path
        self.home.mkdir(parents=True, exist_ok=True)
        self.clock: Clock = ov.get("clock") or SystemClock()
        self.bus = InProcessEventBus()
        self.db_path = config.storage.db_path or str(self.home / "fireside.db")
        self.db: Database = ov.get("db") or Database(self.db_path)
        self.repos = SqlRepositories(self.clock)
        self.transaction = transaction_scope
        self.static_dir: Path | None = None
        self._started = False

        # ---- 网关（INV-9：同一张账本）
        self.secrets = ov.get("secrets") or SecretsStore(self.home)
        self.gateway = ov.get("gateway") or build_gateway(
            config.llm, repos=self.repos, transaction=transaction_scope, clock=self.clock, secrets=self.secrets
        )
        self.media_gateway = ov.get("media_gateway") or build_media_gateway(
            config.mediagen, repos=self.repos, transaction=transaction_scope, clock=self.clock, secrets=self.secrets
        )

        # ---- 存储适配器
        self.blobs = ov.get("blobs") or LocalFsBlobStore(Path(config.storage.blobs_dir or self.home / "blobs"))
        self.image_probe = PillowImageProbe()
        self.audio_probe = SimpleAudioProbe()
        self.cache_store = SqlCacheStore(transaction_scope, table="auto")
        self.derived_cache = SqlCacheStore(transaction_scope, table="derived_cache")
        self.registry = PredicateRegistry(
            PredicateSpec(p.name, p.label_zh, p.single_valued, p.object_kind) for p in config.world.extra_predicates
        )
        self.cast_provider = RepoCastProvider(self.repos)
        self.probe = RepoEntityProbe(self.repos)

        # ---- 模型相关端口（组合层实现）
        self.action_classifier = ov.get("action_classifier", LlmActionClassifier(self.gateway))
        self.ooc_classifier = ov.get("ooc_classifier", LlmOocClassifier(self.gateway))
        self.modal_rewriter = ov.get("modal_rewriter", LlmModalRewriter(self.gateway))
        self.semantic_judge = ov.get("semantic_judge", LlmSemanticJudge(self.gateway))
        self.retrieval = LexicalRetrieval(self.repos)

        # ---- 记忆与推演
        self.hydration = ov.get("hydration") or HydrationService(self.gateway, self.cache_store, config=config.memory)
        # Agent 实例（20-agents.md）：档案每次调用现场读取，调用记录写 agent_traces
        self.agent_host = ov.get("agent_host") or AgentHost(
            self.gateway,
            profiles=RepoProfileSource(self.repos),
            templates=RepoTemplateSource(self.repos),
            traces=RepoTraceSink(self.repos, transaction_scope),
            config=config.agents,
            skill_roots=(BUILTIN_SKILLS, self.home / "skills"),  # 用户技能覆盖同名的内置技能
        )
        self.agents = ov.get("agents") or Agents(
            actor=HostedActorAgent(self.agent_host, self.repos),
            director=HostedDirectorAgent(self.agent_host, self.repos),
            narrator=HostedNarratorAgent(self.agent_host, self.repos),
            summary=HostedSummaryAgent(self.agent_host, self.repos),
            assistant=HostedDirectionAssistant(self.agent_host, self.repos),
            driver=HostedDriverAgent(self.agent_host, self.repos),
        )
        self.coordinator = RunCoordinator()
        self.run_executor = RunExecutor(
            repos=self.repos,
            transaction=transaction_scope,
            gateway=self.gateway,
            hydration=self.hydration,
            agents=self.agents,
            coordinator=self.coordinator,
            config=config.rehearsal,
            registry=self.registry,
            semantic_judge=self.semantic_judge,
            retrieval=self.retrieval,
            on_summary=self._post_act_reminders,
        )
        self.advance_executor = AdvanceExecutor(
            repos=self.repos,
            transaction=transaction_scope,
            gateway=self.gateway,
            hydration=self.hydration,
            driver_agent=self.agents.driver,
            run_executor=self.run_executor,
            coordinator=self.coordinator,
            on_act_opened=self._pre_act_reminders,
            agent_models=self.agent_host,
        )

        # ---- 导出 / 导入
        self.artifacts = LocalArtifactStore(Path(config.export.exports_dir or self.home / "exports"))
        self.import_files = LocalArtifactStore(Path(config.import_.imports_dir or self.home / "imports"))
        self.renderers = exp.RendererRegistry.default(
            blobs=self.blobs, load_entry_points=config.export.load_entry_points
        )
        self.restorer = partial(med.restore_imported_asset, self.blobs, self.repos)
        self.pdf_extractor = ov.get("pdf_extractor")
        self.importers = imp.ImporterRegistry.default(
            extractor=ov.get("extractor") or imp.LlmExtractor(self.gateway),
            record_writer=_ActRecordWriter(self.repos),
            cast_provider=self.cast_provider,
            probe=self.probe,
            load_entry_points=config.import_.load_entry_points,
        )

        # ---- 任务与推送
        self.runner = TaskRunner(max_concurrency=config.server.tasks.max_workers)
        sse = config.server.sse
        self.broadcaster = Broadcaster(
            ring_size=sse.ring_size,
            ring_ttl_s=sse.ring_ttl_s,
            heartbeat_s=sse.heartbeat_s,
            queue_max=sse.queue_max,
            coalesce_s=sse.usage_coalesce_s,
        )
        self.broadcaster.mapper = SseMapper(self.repos, self.broadcaster).map
        self.bus.subscribe(DomainEvent, self.broadcaster.on_domain_event)
        self.bus.subscribe(ActOpened, self._on_act_opened)
        self.claim_limiter = RateLimiter(config.server.claim_rate_per_minute)
        logger.info("container constructed home=%s db=%s", self.home, self.db_path)

    # -------------------------------------------------------------- 启停
    async def start(self) -> None:
        """迁移、绑定数据库、启动推送工作任务、启动恢复、探测本地模型端点。幂等。"""
        if self._started:
            return
        if self.config.storage.auto_migrate:
            report = await self.db.migrate()
            if report.applied:
                logger.info("database migrated: %s (backup=%s)", report.applied, report.backup)
        self.db.bind(bus=self.bus, clock=self.clock)
        await self.broadcaster.start()
        self._started = True
        await self.recover()
        for catalog in (self.gateway.catalog, self.media_gateway.catalog):
            try:
                await catalog.refresh_availability()
            except Exception:  # noqa: BLE001 - 探测失败不影响启动
                logger.warning("model availability refresh failed at startup", exc_info=True)
        logger.info("container started")

    async def shutdown(self) -> None:
        await self.runner.shutdown(self.config.server.tasks.shutdown_grace_s)
        await self.broadcaster.stop()
        self.gateway.close()
        try:
            await self.media_gateway.aclose()
        except Exception:  # noqa: BLE001
            logger.debug("media gateway close failed", exc_info=True)
        await self.db.dispose()
        self._started = False
        logger.info("container shut down")

    async def recover(self) -> dict[str, list[str]]:
        """启动恢复（AC-STO-06）：run 回滚 + E_INTERRUPTED；导出 / 导入 / 素材作业标记失败或续跑。"""
        report: dict[str, list[str]] = {}
        async with transaction_scope():
            report["runs"] = await recover_interrupted(self.repos)
        try:
            async with transaction_scope():
                report["generations"] = list(await med.recover_interrupted(self.repos))
        except Exception:  # noqa: BLE001
            logger.warning("media recovery failed", exc_info=True)
        try:
            async with transaction_scope():
                report["exports"] = list(await exp.interrupt_unfinished(self.repos))
        except Exception:  # noqa: BLE001
            logger.warning("export recovery failed", exc_info=True)
        try:
            resumable = list(await imp.jobs_to_resume(self.repos))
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
    async def _pre_act_reminders(self, act_id: str) -> None:
        from fireside_server.composition import pre_act_reminders_safe

        async with transaction_scope():
            await pre_act_reminders_safe(self.repos, act_id)

    async def _post_act_reminders(self, act_id: str) -> None:
        try:
            async with transaction_scope():
                await ins.post_act_reminders(self.repos, act_id, config=self.config.insight)
        except Exception:  # noqa: BLE001
            logger.warning("post-act reminders failed for %s", act_id, exc_info=True)

    def _on_act_opened(self, evt: ActOpened) -> None:
        """整理草稿（D-014）：订阅 ActOpened(reason=tidy) 建 ActRecord；与读取竞争时 ensure_record 兜底。"""
        if evt.reason != "tidy":
            return

        async def job() -> None:
            try:
                async with transaction_scope():
                    await ensure_record(self.repos, evt.act_id)
            except Exception:  # noqa: BLE001
                logger.debug("tidy record creation deferred for %s", evt.act_id, exc_info=True)

        self.runner.submit("tidy-record", job, ref_type="act", ref_id=f"tidy:{evt.act_id}")

    def after_commit(self, act_id: str) -> None:
        """定稿后预热该幕各段蒸馏（只读路径；缓存写入走 CacheStore 自己的短事务）。"""
        if not self.config.memory.prewarm:
            return

        async def job() -> int:
            act = await self.repos.acts.get(act_id)
            if act is None:
                return 0
            return await self.hydration.prewarm(
                self.repos, act_id, CallContext(channel_id=act.channel_id, act_id=act_id)
            )

        self.runner.submit("prewarm", job, ref_type="act", ref_id=f"prewarm:{act_id}")

    def submit_generation(self, job_id: str) -> None:
        async def job() -> object:
            return await med.run_generation(
                self.repos,
                self.media_gateway,
                self.blobs,
                self.image_probe,
                job_id=job_id,
                transaction=transaction_scope,
                config=self.config.media,
            )

        self.runner.submit("generation", job, ref_type="generation", ref_id=job_id)

    def submit_import(self, job_id: str, kind: str) -> None:
        importer = self.importers.get(kind)

        async def job() -> object:
            return await imp.continue_import(self.repos, transaction_scope, job_id, importer)

        self.runner.submit("import", job, ref_type="import", ref_id=job_id)


__all__ = ["ActCommitted", "Container"]
