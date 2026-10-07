"""memory 端口（06-memory.md §3.1）。

``attribution`` 是调用方（rehearsal）给的 ``fireside_llm.CallContext``：随每次蒸馏 / 独白 / 嵌入调用进入账本。
memory 对它只做透传；``None`` = 无归因（适配器补一个空的 ``CallContext``）。

与设计稿的差异：模型 id 用方法 ``model_for(attribution)`` 取得而不是属性——网关按 purpose 与剧本档位覆盖
解析模型，同一实现在不同剧本下可能落到不同模型，缓存键必须用实际模型。

会调模型的端口（蒸馏 / 独白 / 压缩 / 嵌入）与读写数据库的端口（缓存）都是 ``async``；``model_for`` 与
``TokenCounter.count`` 是纯计算，保持同步。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Protocol

from fireside_kernel.ids import ActId, ChannelId, EntityId, FactId, SeatId, WorldId
from fireside_kernel.repositories import Repositories

from fireside_memory.domain.context import ProfileBlock
from fireside_memory.domain.segment import Segment

if TYPE_CHECKING:
    from fireside_channel.domain.model import Channel, Seat
    from fireside_llm import CallContext
    from fireside_timeline.domain.model import Act
    from fireside_world.domain.model import Entity, EntityKind


class Distiller(Protocol):
    prompt_version: str

    def model_for(self, attribution: CallContext | None) -> str: ...

    async def distill(self, segment: Segment, attribution: CallContext | None) -> str: ...


class Monologuer(Protocol):
    prompt_version: str

    def model_for(self, attribution: CallContext | None) -> str: ...

    async def rewrite(self, distilled: str, profile: ProfileBlock, attribution: CallContext | None) -> str: ...


class Compactor(Protocol):
    prompt_version: str

    def model_for(self, attribution: CallContext | None) -> str: ...

    async def compact(self, blocks: Sequence[str], profile: ProfileBlock, attribution: CallContext | None) -> str: ...


class Embedder(Protocol):
    def model_for(self, attribution: CallContext | None) -> str: ...

    async def embed(self, texts: Sequence[str], attribution: CallContext | None) -> Sequence[Sequence[float]]: ...


class CacheStore(Protocol):
    """派生物缓存。读不开事务；写由实现自己开短事务（hydrate 在只读路径上调用，不占调用方事务）。"""

    async def get(self, key: str) -> str | None: ...

    async def put(self, key: str, value: str, act_id: ActId | None = None) -> None: ...

    async def get_many(self, keys: Sequence[str]) -> Mapping[str, str]: ...

    async def put_many(self, values: Mapping[str, str], act_id: ActId | None = None) -> None: ...


class FactRetrievalIndex(Protocol):
    """只接收已经过知晓范围与血统过滤的候选；先过滤，后排序和截取。"""

    async def lexical_scores(self, query: str, fact_ids: Sequence[FactId], limit: int) -> Mapping[FactId, float]: ...

    async def vector_scores(
        self, query: Sequence[float], vectors: Mapping[FactId, Sequence[float]], limit: int
    ) -> Mapping[FactId, float] | None: ...


class TokenCounter(Protocol):
    def count(self, text: str, model_id: str) -> int: ...


# ---------------------------------------------------------------- 只读仓储（hydrate 用到的那几个方法）
class SeatReader(Protocol):
    async def get(self, seat_id: SeatId) -> Seat | None: ...

    async def by_channel(self, channel_id: ChannelId) -> Sequence[Seat]: ...


class ChannelReader(Protocol):
    async def get(self, channel_id: ChannelId) -> Channel | None: ...


class ActReader(Protocol):
    async def get(self, act_id: ActId) -> Act | None: ...

    async def lineage(self, act_id: ActId) -> Sequence[Act]: ...

    async def depth_of(self, act_ids: Iterable[ActId]) -> dict[ActId, int]: ...


class EntityReader(Protocol):
    async def get(self, entity_id: EntityId) -> Entity | None: ...

    async def list(
        self, world_id: WorldId, *, kind: EntityKind | None = None, include_archived: bool = False
    ) -> Sequence[Entity]: ...


class MemoryRepos(Repositories, Protocol):
    """hydrate 读取的仓储（全部只读）。

    事件只经 ``ChannelQueryService.visible_events``、设定只经 ``WorldQueryService.facts_known_on_lineage``——
    这两个查询服务由容器注入 ``HydrationService``（它们各自的仓储由组合根绑定）。
    """

    @property
    def seats(self) -> SeatReader: ...

    @property
    def channels(self) -> ChannelReader: ...

    @property
    def acts(self) -> ActReader: ...

    @property
    def entities(self) -> EntityReader: ...

    @property
    def memory_index(self) -> FactRetrievalIndex: ...
