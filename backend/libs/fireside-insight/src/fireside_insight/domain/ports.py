"""insight 端口（09-insight.md §3.1）。

insight 不 import ``fireside_llm`` / ``fireside_rehearsal`` / ``fireside_curation``：
rehearsal 与 curation 的数据经 UoW 仓储方法只读（``act_records`` / ``fact_refs`` / ``candidates`` /
``annotations`` / ``conflicts``）；模型相关端口只有 ``OocClassifier`` 与 ``ModalRewriter``，由组装层实现，
缺省 Null。``compare`` / ``dead_facts`` / 提醒的代码路径不持有任何模型端口（``X-LLM-Calls: 0`` 的结构性保证）。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from fireside_channel.domain.model import Event
from fireside_kernel.uow import UnitOfWork

from fireside_insight.domain.reminder import Reminder


class OocClassifier(Protocol):
    """purpose ``classify_ooc``；受限输出为枚举 {stuck, bored, confused, meta}。一批一次调用。"""

    version: str

    def classify(self, events: Sequence[Event]) -> Sequence[tuple[str, str]]: ...


class ModalRewriter(Protocol):
    """purpose ``fold_rewrite``；仅折叠第三步使用。``rewritten`` 为 False 表示原样返回。"""

    rewritten: bool

    def to_conditionals(self, assertions: Sequence[str], condition: str) -> Sequence[str]: ...


class DerivedCache(Protocol):
    """观测缓存（derived_cache）。值为字符串（JSON 文本）。"""

    def get(self, key: str) -> str | None: ...

    def put(self, key: str, value: str, act_id: str | None = None) -> None: ...


class ReminderRepository(Protocol):
    def list_for_act(self, act_id: str, timing: str | None = None) -> Sequence[Reminder]: ...

    def upsert_by_key(self, items: Sequence[Reminder]) -> Sequence[Reminder]: ...

    def get(self, reminder_id: str) -> Reminder | None: ...

    def save(self, item: Reminder) -> None: ...

    def delete_unshown_not_in(self, act_id: str, timing: str, keys: Sequence[str]) -> None: ...

    def delete_for_act(self, act_id: str) -> None: ...


class InsightUow(UnitOfWork, Protocol):
    acts: Any
    branches: Any
    channels: Any
    seats: Any
    events: Any
    entities: Any
    facts: Any
    terminations: Any
    fact_refs: Any  # invoked_in(act_ids) -> Mapping[act_id, frozenset[fact_id]]
    act_records: Any  # present_seat_ids(act_id) / direction_text(act_id)
    candidates: Any  # list_for_act(act_id)（curation）
    annotations: Any  # open_threads(channel_id)（curation）
    conflicts: Any  # open_for_lineage(channel_id, act_ids) -> list[str]（curation）
    reminders: ReminderRepository
    derived_cache: Any


EmbeddingVectors = Mapping[str, Sequence[float]]
