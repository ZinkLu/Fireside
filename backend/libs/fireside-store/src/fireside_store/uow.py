"""SQLite 工作单元（14-store.md §4.9）。

- 写 UoW：获取进程内写锁 → ``BEGIN IMMEDIATE``；必须短（不得在写事务内调用模型）。
- 只读 UoW（``readonly=True``）：``BEGIN DEFERRED`` + ``PRAGMA query_only``，WAL 下不阻塞写者。
- ``commit()`` 成功后把事务内 ``collect`` 的领域事件交给总线；回滚则丢弃（AC-KER-02）。
- 仓储按属性名懒加载（``REPOSITORIES`` 登记表），同一连接、同一事务。
- 触发器 RAISE / 唯一索引冲突被翻译成 ``DomainError``。
"""

from __future__ import annotations

import importlib
import logging
import re
import sqlite3
from dataclasses import replace
from typing import Any

from fireside_kernel.clock import Clock, SystemClock
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.events import BufferedCollector, DomainEvent, EventBus, InProcessEventBus

from fireside_store.db import Database

logger = logging.getLogger(__name__)

# 属性名 → "模块:类"（相对 fireside_store）。仓储构造签名：Cls(conn, uow)
REPOSITORIES: dict[str, str] = {
    # world
    "worlds": "repos.world:SqliteWorldRepository",
    "entities": "repos.world:SqliteEntityRepository",
    "facts": "repos.world:SqliteFactRepository",
    "terminations": "repos.world:SqliteTerminationRepository",
    "fact_refs": "repos.world:SqliteFactReferenceRepository",
    # timeline
    "timelines": "repos.timeline:SqliteTimelineRepository",
    "acts": "repos.timeline:SqliteActRepository",
    "branches": "repos.timeline:SqliteBranchRepository",
    # channel
    "channels": "repos.channel:SqliteChannelRepository",
    "seats": "repos.channel:SqliteSeatRepository",
    "sub_channels": "repos.channel:SqliteSubChannelRepository",
    "events": "repos.channel:SqliteEventRepository",
    # rehearsal
    "act_records": "repos.rehearsal:SqliteActRecordRepository",
    "runs": "repos.rehearsal:SqliteRunRepository",
    "advance_tasks": "repos.rehearsal:SqliteAdvanceTaskRepository",
    # curation
    "candidates": "repos.curation:SqliteCandidateRepository",
    "conflicts": "repos.curation:SqliteConflictRepository",
    "annotations": "repos.curation:SqliteAnnotationRepository",
    # insight
    "reminders": "repos.insight:SqliteReminderRepository",
    # llm 账本与缓存
    "usage": "repos.llm:SqliteUsageRepository",
    "embedding_cache": "repos.llm:SqliteEmbeddingCacheRepository",
    "distill_cache": "repos.caches:SqliteDistillCacheRepository",
    "monologue_cache": "repos.caches:SqliteMonologueCacheRepository",
    "derived_cache": "repos.caches:SqliteDerivedCacheRepository",
    # export / import
    "exports": "repos.export:SqliteExportJobRepository",
    "imports": "repos.import_:SqliteImportRepository",
    # media
    "media_assets": "repos.media:SqliteMediaAssetRepository",
    "media_bindings": "repos.media:SqliteMediaBindingRepository",
    "style_presets": "repos.media:SqliteStylePresetRepository",
    "generations": "repos.media:SqliteGenerationJobRepository",
    # access
    "principals": "repos.access:SqlitePrincipalRepository",
    "sessions": "repos.access:SqliteSessionRepository",
    "invites": "repos.access:SqliteInviteRepository",
    # agents（20-agents.md §6）
    "agent_profiles": "repos.agents:SqliteAgentProfileRepository",
    "agent_traces": "repos.agents:SqliteAgentTraceRepository",
    # 设置与示例安装记录
    "settings": "repos.settings:SqliteSettingsRepository",
    "sample_installs": "repos.settings:SqliteSampleInstallRepository",
}

_ERR_RE = re.compile(r"ERR:(E_[A-Z_]+):(\w+)")

_UNIQUE_MAP: tuple[tuple[str, ErrorCode, str], ...] = (
    ("acts.branch_id", ErrorCode.E_DRAFT_EXISTS, "这条平行线已经有一幕草稿"),
    ("branches.draft_act_id", ErrorCode.E_DRAFT_EXISTS, "这条平行线已经有一幕草稿"),
    ("runs.branch_id", ErrorCode.E_RUN_ACTIVE, "这条平行线正在推演"),
    ("seats.channel_id, seats.entity_id", ErrorCode.E_VALIDATION, "同一个角色只能有一个席位"),
    ("seats.channel_id", ErrorCode.E_INTERNAL, "驱动席重复"),
    ("events.act_id, events.seq", ErrorCode.E_INTERNAL, "幕内序号冲突"),
)


def translate_sqlite_error(exc: sqlite3.Error) -> DomainError:
    msg = str(exc)
    m = _ERR_RE.search(msg)
    if m:
        code = ErrorCode(m.group(1))
        table = m.group(2)
        text = {
            ErrorCode.E_ACT_NOT_DRAFT: "这一幕已经定稿，不能再改",
            ErrorCode.E_IMMUTABLE: "这条记录一经写下就不可改写",
            ErrorCode.E_TIP_MOVED: "这一幕所在的平行线已经往前走了",
        }.get(code, msg)
        return DomainError(code, text, {"table": table})
    if "UNIQUE constraint failed" in msg:
        for needle, code, text in _UNIQUE_MAP:
            if needle in msg:
                return DomainError(code, text, {"constraint": msg})
        return DomainError(ErrorCode.E_VALIDATION, "重复的记录", {"constraint": msg})
    if "FOREIGN KEY constraint failed" in msg:
        return DomainError(ErrorCode.E_VALIDATION, "引用的对象不存在", {"constraint": msg})
    if "CHECK constraint failed" in msg or "NOT NULL constraint failed" in msg:
        return DomainError(ErrorCode.E_VALIDATION, "数据不合法", {"constraint": msg})
    if "database is locked" in msg:
        return DomainError(ErrorCode.E_INTERNAL, "数据库忙", {"reason": "locked"})
    if "readonly" in msg or "attempt to write" in msg:
        return DomainError(ErrorCode.E_INTERNAL, "只读事务中不能写入", {"reason": "readonly"})
    return DomainError(ErrorCode.E_INTERNAL, "数据库错误", {"sqlite": msg})


class _RepoProxy:
    """把仓储方法抛出的 sqlite3.Error 翻译成 DomainError。"""

    __slots__ = ("_target",)

    def __init__(self, target: Any) -> None:
        self._target = target

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._target, name)
        if not callable(attr):
            return attr

        def _call(*args: Any, **kwargs: Any) -> Any:
            try:
                return attr(*args, **kwargs)
            except sqlite3.Error as exc:
                err = translate_sqlite_error(exc)
                logger.debug("sqlite error in %s.%s → %s", type(self._target).__name__, name, err.code)
                raise err from exc

        return _call


def _resolve(spec: str) -> type:
    module, _, cls = spec.partition(":")
    mod = importlib.import_module(f"fireside_store.{module}")
    return getattr(mod, cls)


class SqliteUnitOfWork:
    def __init__(self, db: Database, bus: EventBus, clock: Clock, *, readonly: bool = False) -> None:
        self.db = db
        self.bus = bus
        self.clock = clock
        self.readonly = readonly
        self.collector = BufferedCollector()
        self.conn: sqlite3.Connection | None = None
        self._repos: dict[str, Any] = {}
        self._locked = False
        self._done = False

    # ------------------------------------------------------------ 生命周期
    def __enter__(self) -> SqliteUnitOfWork:
        if not self.readonly:
            self.db.write_lock.acquire()
            self._locked = True
        try:
            self.conn = self.db.connect(readonly=self.readonly)
            self.conn.execute("BEGIN DEFERRED" if self.readonly else "BEGIN IMMEDIATE")
        except Exception:
            self._release()
            raise
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        try:
            if not self._done:
                self.rollback()
        finally:
            self._release()

    def _release(self) -> None:
        if self.conn is not None:
            self.conn.close()
            self.conn = None
        if self._locked:
            self._locked = False
            self.db.write_lock.release()

    def commit(self) -> None:
        if self._done:
            return
        assert self.conn is not None, "UnitOfWork not entered"
        try:
            self.conn.execute("COMMIT")
        except sqlite3.Error as exc:
            self.conn.execute("ROLLBACK")
            self._done = True
            self.collector.clear()
            raise translate_sqlite_error(exc) from exc
        self._done = True
        events = self.collector.drain()
        if events:
            logger.debug("uow committed; publishing %d event(s): %s", len(events), [e.name for e in events])
            self.bus.publish(events)

    def rollback(self) -> None:
        if self._done:
            return
        if self.conn is not None:
            try:
                self.conn.execute("ROLLBACK")
            except sqlite3.Error:  # 事务可能已被 SQLite 自动回滚
                logger.debug("rollback on already-closed transaction ignored")
        dropped = len(self.collector)
        self.collector.clear()
        self._done = True
        if dropped:
            logger.debug("uow rolled back; dropped %d event(s)", dropped)

    # ------------------------------------------------------------ 事件
    def collect(self, event: DomainEvent) -> None:
        if event.occurred_at is None:
            event = replace(event, occurred_at=self.clock.now())
        self.collector.collect(event)

    # ------------------------------------------------------------ 仓储
    def __getattr__(self, name: str) -> Any:
        spec = REPOSITORIES.get(name)
        if spec is None:
            raise AttributeError(name)
        if self.conn is None:
            raise RuntimeError(f"repository {name!r} accessed outside of an active UnitOfWork")
        repo = self._repos.get(name)
        if repo is None:
            repo = _RepoProxy(_resolve(spec)(self.conn, self))
            self._repos[name] = repo
        return repo

    def execute(self, sql: str, params: Any = ()) -> sqlite3.Cursor:
        assert self.conn is not None
        try:
            return self.conn.execute(sql, params)
        except sqlite3.Error as exc:
            raise translate_sqlite_error(exc) from exc


class UnitOfWorkFactory:
    """``factory()`` → 写 UoW；``factory(readonly=True)`` → 只读 UoW。"""

    def __init__(self, db: Database, bus: EventBus | None = None, clock: Clock | None = None) -> None:
        self.db = db
        self.bus = bus or InProcessEventBus()
        self.clock = clock or SystemClock()

    def __call__(self, *, readonly: bool = False) -> SqliteUnitOfWork:
        return SqliteUnitOfWork(self.db, self.bus, self.clock, readonly=readonly)
