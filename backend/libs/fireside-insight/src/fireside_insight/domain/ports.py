"""insight 端口（09-insight.md §3.1）。

insight 不 import ``fireside_llm`` / ``fireside_rehearsal`` / ``fireside_curation`` / ``fireside_store``：
rehearsal 与 curation 的数据经仓储方法只读（``act_records`` / ``fact_refs`` / ``candidates`` /
``annotations`` / ``conflicts``），这里只声明 insight 用到的最窄形状；模型相关端口只有 ``OocClassifier`` 与
``ModalRewriter``，由组装层实现，缺省 Null。``compare`` / ``dead_facts`` / 提醒的代码路径不持有任何模型端口
（``X-LLM-Calls: 0`` 的结构性保证）。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import NamedTuple, Protocol

from fireside_channel.domain.model import Event
from fireside_channel.domain.ports import ChannelRepository, EventRepository, SeatRepository
from fireside_kernel.attribution import ModelAttribution
from fireside_kernel.ids import ActId, AnnotationId, ChannelId, ConflictId, EventId, ReminderId, SeatId, WorldId
from fireside_kernel.repositories import Repositories
from fireside_kernel.triple import Triple
from fireside_timeline.domain.ports import ActRepository, BranchRepository
from fireside_world.domain.model import Entity, EntityKind, Fact, Layer
from fireside_world.domain.ports import FactReferenceRepository, TerminationRepository

from fireside_insight.domain.reminder import Reminder, ReminderTiming


# ------------------------------------------------------------------ 模型端口（组装层实现）
class OocLabel(NamedTuple):
    """分类器对一条桌外发言给出的标签（未经校验；用例只接受 ``OOC_TAGS`` 里的值）。"""

    event_id: EventId
    tag: str


class OocClassifier(Protocol):
    """purpose ``classify_ooc``；受限输出为枚举 {stuck, bored, confused, meta}。一批一次调用。"""

    @property
    def version(self) -> str: ...

    async def classify(self, events: Sequence[Event], *, attribution: ModelAttribution) -> Sequence[OocLabel]: ...


class ModalRewriter(Protocol):
    """purpose ``fold_rewrite``；仅折叠第三步使用。``rewritten`` 为 False 表示原样返回。"""

    @property
    def rewritten(self) -> bool: ...

    async def to_conditionals(
        self, assertions: Sequence[str], condition: str, *, attribution: ModelAttribution
    ) -> Sequence[str]: ...


class DerivedCache(Protocol):
    """观测缓存（derived_cache）。值为字符串（JSON 文本）。

    既是 ``repos.derived_cache`` 的形状（随调用方的写事务读写），也是独立缓存（``fireside_memory.CacheStore``，
    每次读写自己开短事务）的形状——后者让只读路径也能写回观测结果。
    """

    async def get(self, key: str) -> str | None: ...

    async def put(self, key: str, value: str, act_id: ActId | None = None) -> None: ...


# ------------------------------------------------------------------ 本包仓储
class ReminderRepository(Protocol):
    async def list_for_act(self, act_id: ActId, timing: ReminderTiming | None = None) -> Sequence[Reminder]: ...

    async def upsert_by_key(self, items: Sequence[Reminder]) -> Sequence[Reminder]: ...

    async def get(self, reminder_id: ReminderId) -> Reminder | None: ...

    async def save(self, item: Reminder) -> None: ...

    async def delete_unshown_not_in(self, act_id: ActId, timing: ReminderTiming, keys: Sequence[str]) -> None: ...

    async def delete_for_act(self, act_id: ActId) -> None: ...


# ------------------------------------------------------------------ 别的上下文的只读形状（最窄）
class CandidateView(Protocol):
    """curation 的事实候选：提及只看语句与三元组。"""

    @property
    def statement(self) -> str: ...

    @property
    def structured(self) -> Triple | None: ...


class AnnotationView(Protocol):
    """curation 的批注：未收线头只看 id / 所在幕 / 文本。"""

    @property
    def id(self) -> AnnotationId: ...

    @property
    def act_id(self) -> ActId: ...

    @property
    def text(self) -> str: ...


class EntityReads(Protocol):
    """world 的 ``entities``：只需按世界列出（含归档，供名表与标签）。"""

    async def list(
        self, world_id: WorldId, *, kind: EntityKind | None = None, include_archived: bool = False
    ) -> Sequence[Entity]: ...


class FactReads(Protocol):
    """world 的 ``facts``：只需按世界 / 层 / 剧本列出。"""

    async def by_world(
        self, world_id: WorldId, *, layer: Layer | None = None, channel_id: ChannelId | None = None
    ) -> Sequence[Fact]: ...


class ActRecordReads(Protocol):
    """rehearsal 的 ``act_records``。"""

    async def present_seat_ids(self, act_id: ActId) -> Sequence[SeatId] | None: ...

    async def direction_text(self, act_id: ActId) -> str | None: ...


class CandidateReads(Protocol):
    async def list_for_act(self, act_id: ActId) -> Sequence[CandidateView]: ...


class AnnotationReads(Protocol):
    async def open_threads(self, channel_id: ChannelId) -> Sequence[AnnotationView]: ...


class ConflictReads(Protocol):
    async def open_for_lineage(self, channel_id: ChannelId, act_ids: Sequence[ActId]) -> Sequence[ConflictId]: ...


class EmbeddingCacheReads(Protocol):
    """llm 的嵌入缓存：键 ``(sha256(text), model)``；只读，缺失即缺失（insight 绝不发起嵌入计算）。"""

    async def get_many(self, keys: Sequence[tuple[str, str]]) -> Mapping[tuple[str, str], Sequence[float]]: ...


class InsightRepos(Repositories, Protocol):
    """insight 读写的仓储（只读属性：``SqlRepositories`` 以 ``cached_property`` 提供）。"""

    @property
    def acts(self) -> ActRepository: ...

    @property
    def branches(self) -> BranchRepository: ...

    @property
    def channels(self) -> ChannelRepository: ...

    @property
    def seats(self) -> SeatRepository: ...

    @property
    def events(self) -> EventRepository: ...

    @property
    def entities(self) -> EntityReads: ...

    @property
    def facts(self) -> FactReads: ...

    @property
    def terminations(self) -> TerminationRepository: ...

    @property
    def fact_refs(self) -> FactReferenceRepository: ...

    @property
    def act_records(self) -> ActRecordReads: ...

    @property
    def candidates(self) -> CandidateReads: ...

    @property
    def annotations(self) -> AnnotationReads: ...

    @property
    def conflicts(self) -> ConflictReads: ...

    @property
    def reminders(self) -> ReminderRepository: ...

    @property
    def derived_cache(self) -> DerivedCache: ...

    @property
    def embedding_cache(self) -> EmbeddingCacheReads: ...


EmbeddingVectors = Mapping[str, Sequence[float]]
