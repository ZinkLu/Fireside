"""组合根（15-server.md §4.1）：构造顺序固定，测试可经 ``overrides`` 替换任一层。不引入 DI 框架（A11）。"""

from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict, deque
from functools import partial
from pathlib import Path
from typing import Any

from fireside_agents import AgentHost
from fireside_agents.application.profiles import UowProfileSource, UowTraceSink
from fireside_kernel.clock import Clock, SystemClock
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.events import ActCommitted, ActOpened, DomainEvent, InProcessEventBus
from fireside_llm import SecretsStore, build_gateway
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
from fireside_rehearsal.application.advance import AdvanceExecutor
from fireside_rehearsal.application.cast import UowCastProvider, UowEntityProbe
from fireside_rehearsal.application.runs import Agents, RunCoordinator, RunExecutor, recover_interrupted
from fireside_store.db import Database
from fireside_store.files.blobs import LocalFsBlobStore
from fireside_store.files.probes import PillowImageProbe, SimpleAudioProbe
from fireside_store.repos.caches import SqliteCacheStore
from fireside_store.uow import UnitOfWorkFactory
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
from fireside_server.sse_mapping import make_mapper
from fireside_server.tasks import TaskRunner

logger = logging.getLogger(__name__)


class RateLimiter:
    """邀请领取的简单限速（每 IP 每分钟 N 次，内存计数）。"""

    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str) -> None:
        now = time.time()
        with self._lock:
            q = self._hits[key]
            while q and q[0] < now - 60:
                q.popleft()
            if len(q) >= self.per_minute:
                raise DomainError(ErrorCode.E_VALIDATION, "尝试太频繁，请稍后再试", {"reason": "rate_limited"})
            q.append(now)


class _ActRecordWriter:
    """剧本导入写幕内容（ActRecord 属 rehearsal；import 包不 import rehearsal）。"""

    def write(self, uow: Any, act_id: str, *, direction_text: str, present_seat_ids: Any) -> None:
        from fireside_rehearsal.domain.model import ActRecord, Direction
        from fireside_rehearsal.domain.rules import empty_summary

        uow.act_records.save(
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
        db_path = config.storage.db_path or str(self.home / "fireside.db")
        self.db = ov.get("db") or Database(db_path)
        if config.storage.auto_migrate:
            self.db.migrate()
        self.uow = UnitOfWorkFactory(self.db, self.bus, self.clock)

        # ---- 网关（INV-9：同一张账本）
        self.secrets = ov.get("secrets") or SecretsStore(self.home)
        self.gateway = ov.get("gateway") or build_gateway(
            config.llm, uow_factory=self.uow, clock=self.clock, secrets=self.secrets
        )
        self.media_gateway = ov.get("media_gateway") or build_media_gateway(
            config.mediagen, uow_factory=self.uow, clock=self.clock, secrets=self.secrets
        )

        # ---- 存储适配器
        self.blobs = ov.get("blobs") or LocalFsBlobStore(Path(config.storage.blobs_dir or self.home / "blobs"))
        self.image_probe = PillowImageProbe()
        self.audio_probe = SimpleAudioProbe()
        self.cache_store = SqliteCacheStore(self.uow, table="auto")
        self.derived_cache = SqliteCacheStore(self.uow, table="derived_cache")
        self.registry = PredicateRegistry(
            PredicateSpec(p.name, p.label_zh, p.single_valued, p.object_kind) for p in config.world.extra_predicates
        )

        # ---- 模型相关端口（组合层实现）
        self.action_classifier = ov.get("action_classifier", LlmActionClassifier(self.gateway))
        self.ooc_classifier = ov.get("ooc_classifier", LlmOocClassifier(self.gateway))
        self.modal_rewriter = ov.get("modal_rewriter", LlmModalRewriter(self.gateway))
        self.semantic_judge = ov.get("semantic_judge", LlmSemanticJudge(self.gateway))
        self.retrieval = LexicalRetrieval(self.uow)

        # ---- 记忆与推演
        self.hydration = ov.get("hydration") or HydrationService(self.gateway, self.cache_store, config=config.memory)
        # Agent 实例（20-agents.md）：档案每次调用现场读取，调用记录写 agent_traces
        self.agent_host = ov.get("agent_host") or AgentHost(
            self.gateway,
            profiles=UowProfileSource(self.uow),
            traces=UowTraceSink(self.uow),
            config=config.agents,
        )
        self.agents = ov.get("agents") or Agents(
            actor=HostedActorAgent(self.agent_host, self.uow),
            director=HostedDirectorAgent(self.agent_host, self.uow),
            narrator=HostedNarratorAgent(self.agent_host, self.uow),
            summary=HostedSummaryAgent(self.agent_host, self.uow),
            assistant=HostedDirectionAssistant(self.agent_host, self.uow),
            driver=HostedDriverAgent(self.agent_host, self.uow),
        )
        self.coordinator = RunCoordinator()
        self.run_executor = RunExecutor(
            uow_factory=self.uow,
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
            uow_factory=self.uow,
            gateway=self.gateway,
            hydration=self.hydration,
            driver_agent=self.agents.driver,
            run_executor=self.run_executor,
            coordinator=self.coordinator,
            on_act_opened=self._pre_act_reminders,
        )

        # ---- 导出 / 导入
        self.artifacts = self._build_artifacts()
        self.import_files = self._build_import_files()
        import fireside_export as exp
        import fireside_import as imp
        import fireside_media as med

        self.renderers = exp.RendererRegistry.default(
            blobs=self.blobs, load_entry_points=config.export.load_entry_points
        )
        self.restorer = partial(med.restore_imported_asset, self.blobs)
        self.pdf_extractor = ov.get("pdf_extractor")
        self.importers = imp.ImporterRegistry.default(
            extractor=ov.get("extractor") or imp.LlmExtractor(self.gateway),
            record_writer=_ActRecordWriter(),
            cast_provider_factory=UowCastProvider,
            probe_factory=UowEntityProbe,
            load_entry_points=config.import_.load_entry_points,
        )

        # ---- 任务与推送
        self.runner = TaskRunner(max_workers=config.server.tasks.max_workers)
        sse = config.server.sse
        self.broadcaster = Broadcaster(
            ring_size=sse.ring_size,
            ring_ttl_s=sse.ring_ttl_s,
            heartbeat_s=sse.heartbeat_s,
            queue_max=sse.queue_max,
            coalesce_s=sse.usage_coalesce_s,
        )
        self.broadcaster.mapper = make_mapper(self.uow, self.broadcaster)
        self.bus.subscribe(DomainEvent, self.broadcaster.on_domain_event)
        self.bus.subscribe(ActOpened, self._on_act_opened)
        self.claim_limiter = RateLimiter(config.server.claim_rate_per_minute)
        logger.info("container ready home=%s db=%s", self.home, db_path)

    # -------------------------------------------------------------- 可选组件
    def _build_artifacts(self) -> Any:
        try:
            from fireside_store.files.artifacts import LocalArtifactStore

            return LocalArtifactStore(Path(self.config.export.exports_dir or self.home / "exports"))
        except Exception:  # noqa: BLE001
            logger.warning("artifact store unavailable", exc_info=True)
            return None

    def _build_import_files(self) -> Any:
        try:
            from fireside_store.files.artifacts import LocalArtifactStore

            return LocalArtifactStore(Path(self.config.import_.imports_dir or self.home / "imports"))
        except Exception:  # noqa: BLE001
            logger.warning("import file store unavailable", exc_info=True)
            return None

    # -------------------------------------------------------------- 钩子
    def _pre_act_reminders(self, act_id: str) -> None:
        from fireside_server.composition import pre_act_reminders_safe

        with self.uow() as u:
            pre_act_reminders_safe(u, act_id)
            u.commit()

    def _post_act_reminders(self, act_id: str) -> None:
        try:
            import fireside_insight as ins

            with self.uow() as u:
                ins.post_act_reminders(u, act_id, config=self.config.insight)
                u.commit()
        except Exception:  # noqa: BLE001
            logger.warning("post-act reminders failed for %s", act_id, exc_info=True)

    def _on_act_opened(self, evt: ActOpened) -> None:
        """整理草稿（D-014）：订阅 ActOpened(reason=tidy) 建 ActRecord；与读取竞争时 ensure_record 兜底。"""
        if evt.reason != "tidy":
            return
        from fireside_rehearsal.application.acts import ensure_record

        def job() -> None:
            try:
                with self.uow() as u:
                    ensure_record(u, evt.act_id)
                    u.commit()
            except Exception:  # noqa: BLE001
                logger.debug("tidy record creation deferred for %s", evt.act_id, exc_info=True)

        threading.Thread(target=job, name="tidy-record", daemon=True).start()

    def after_commit(self, act_id: str) -> None:
        """定稿后预热该幕各段蒸馏（只读 UoW；缓存写入走 CacheStore 自己的短事务）。"""
        if not self.config.memory.prewarm:
            return

        def job() -> int:
            from fireside_llm import CallContext

            with self.uow(readonly=True) as u:
                act = u.acts.get(act_id)
                return self.hydration.prewarm(u, act_id, CallContext(channel_id=act.channel_id, act_id=act_id))

        self.runner.submit("prewarm", job, ref_type="act", ref_id=f"prewarm:{act_id}")

    def submit_generation(self, job_id: str) -> None:
        import fireside_media as med

        fn = partial(
            med.run_generation,
            self.uow,
            self.media_gateway,
            self.blobs,
            self.image_probe,
            job_id=job_id,
            config=self.config.media,
        )
        self.runner.submit("generation", fn, ref_type="generation", ref_id=job_id)

    # -------------------------------------------------------------- 启停
    def recover(self) -> dict[str, list[str]]:
        """启动恢复（AC-STO-06）：run 回滚 + E_INTERRUPTED；导出 / 导入 / 素材作业标记失败或续跑。"""
        report: dict[str, list[str]] = {}
        with self.uow() as u:
            report["runs"] = recover_interrupted(u)
            u.commit()
        try:
            import fireside_media as med

            with self.uow() as u:
                report["generations"] = med.recover_interrupted(u)
                u.commit()
        except Exception:  # noqa: BLE001
            logger.warning("media recovery failed", exc_info=True)
        report.update(self._recover_transfer())
        if any(report.values()):
            logger.warning("startup recovery report: %s", report)
        return report

    def _recover_transfer(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        try:
            import fireside_export as exp

            with self.uow() as u:
                out["exports"] = list(exp.interrupt_unfinished(u))
                u.commit()
        except Exception:  # noqa: BLE001
            logger.debug("export recovery skipped", exc_info=True)
        try:
            import fireside_import as imp

            with self.uow(readonly=True) as u:
                jobs = [(jid, u.imports.get_job(jid).kind) for jid in imp.jobs_to_resume(u)]
            out["imports"] = [jid for jid, _ in jobs]
            for job_id, kind in jobs:
                importer = self.importers.get(kind)
                self.runner.submit(
                    "import", partial(imp.continue_import, self.uow, job_id, importer), ref_type="import", ref_id=job_id
                )
        except Exception:  # noqa: BLE001
            logger.debug("import recovery skipped", exc_info=True)
        return out

    def shutdown(self) -> None:
        self.runner.shutdown(self.config.server.tasks.shutdown_grace_s)
        for g in (self.gateway, self.media_gateway):
            close = getattr(g, "close", None)
            if close:
                try:
                    close()
                except Exception:  # noqa: BLE001
                    logger.debug("gateway close failed", exc_info=True)
        logger.info("container shut down")


__all__ = ["ActCommitted", "Container"]
