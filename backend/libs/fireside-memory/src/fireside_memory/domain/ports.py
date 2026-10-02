"""memory 端口（06-memory.md §3.1）。

``attribution`` 是调用方（rehearsal）给的 ``fireside_llm.CallContext``：随每次蒸馏 / 独白 / 嵌入调用进入账本。
memory 对它只做透传，因此这里标注为 ``Any``（避免领域层依赖 llm 的具体类型）。

与设计稿的差异：模型 id 用方法 ``model_for(attribution)`` 取得而不是属性——网关按 purpose 与剧本档位覆盖
解析模型，同一实现在不同剧本下可能落到不同模型，缓存键必须用实际模型。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol

from fireside_kernel.uow import UnitOfWork

from fireside_memory.domain.context import ProfileBlock
from fireside_memory.domain.segment import Segment


class Distiller(Protocol):
    prompt_version: str

    def model_for(self, attribution: Any) -> str: ...

    def distill(self, segment: Segment, attribution: Any) -> str: ...


class Monologuer(Protocol):
    prompt_version: str

    def model_for(self, attribution: Any) -> str: ...

    def rewrite(self, distilled: str, profile: ProfileBlock, attribution: Any) -> str: ...


class Compactor(Protocol):
    prompt_version: str

    def model_for(self, attribution: Any) -> str: ...

    def compact(self, blocks: Sequence[str], profile: ProfileBlock, attribution: Any) -> str: ...


class Embedder(Protocol):
    def model_for(self, attribution: Any) -> str: ...

    def embed(self, texts: Sequence[str], attribution: Any) -> Sequence[Sequence[float]]: ...


class CacheStore(Protocol):
    """派生物缓存。实现必须自己管理短事务（hydrate 可在只读 UoW 中调用）。"""

    def get(self, key: str) -> str | None: ...

    def put(self, key: str, value: str, act_id: str | None = None) -> None: ...


class TokenCounter(Protocol):
    def count(self, text: str, model_id: str) -> int: ...


class MemoryUow(UnitOfWork, Protocol):
    """hydrate 读取的仓储（全部只读）。事件只经 ``fireside_channel.application.queries.visible_events``。"""

    seats: Any
    channels: Any
    acts: Any
    entities: Any
    facts: Any
    terminations: Any
    events: Any
