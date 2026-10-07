"""谓词受控词表（03-world.md §2.5，D-028：不含 caused）。"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from fireside_kernel.errors import ValidationError
from fireside_kernel.triple import Triple

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PredicateSpec:
    name: str
    label_zh: str
    single_valued: bool
    object_kind: Literal["entity", "literal", "either"]


BUILTIN: tuple[PredicateSpec, ...] = (
    PredicateSpec("located_in", "位于", True, "entity"),
    PredicateSpec("status_is", "状态是", True, "literal"),
    PredicateSpec("owns", "拥有", False, "entity"),
    PredicateSpec("related_to", "关系是", False, "entity"),
    PredicateSpec("knows", "知道", False, "either"),
    PredicateSpec("believes", "以为", False, "literal"),
    PredicateSpec("wants", "想要", False, "either"),
    PredicateSpec("hostile_to", "敌对于", False, "entity"),
    PredicateSpec("allied_with", "结盟", False, "entity"),
    PredicateSpec("member_of", "属于", False, "entity"),
    PredicateSpec("has_trait", "特质", False, "literal"),
    PredicateSpec("owes", "欠", False, "entity"),
    PredicateSpec("holds", "持有", False, "either"),
)

FORBIDDEN = frozenset({"caused"})

#: 单值约束按 qualifier 细分维度的谓词：status_is 的 qualifier 写"哪方面的状态"（账号、健康……），
#: 同一主语不同维度的状态可以同时成立；只有同维度、不同值才互斥。
ASPECT_QUALIFIED = frozenset({"status_is"})


def single_value_slot[S: str](subject: S, predicate: str, qualifier: str | None) -> tuple[S, str, str]:
    """单值谓词的"槽位"：同一槽位上只能有一个值。"""
    aspect = (qualifier or "").strip() if predicate in ASPECT_QUALIFIED else ""
    return (subject, predicate, aspect)


class PredicateRegistry:
    def __init__(self, extra: Iterable[PredicateSpec] = ()) -> None:
        self._specs: dict[str, PredicateSpec] = {p.name: p for p in BUILTIN}
        for p in extra:
            if p.name in FORBIDDEN:
                raise ValidationError("因果不进图：谓词 caused 不被接受", {"predicate": p.name})
            logger.info("predicate registry extended with %s", p.name)
            self._specs[p.name] = p

    def names(self) -> list[str]:
        return list(self._specs)

    def get(self, name: str) -> PredicateSpec | None:
        return self._specs.get(name)

    def is_single_valued(self, name: str) -> bool:
        spec = self._specs.get(name)
        return bool(spec and spec.single_valued)

    @property
    def single_valued(self) -> frozenset[str]:
        return frozenset(n for n, s in self._specs.items() if s.single_valued)

    def validate(self, t: Triple) -> None:
        spec = self._specs.get(t.predicate)
        if spec is None:
            raise ValidationError(f"谓词不在词表中：{t.predicate}", {"predicate": t.predicate, "allowed": self.names()})
        if spec.object_kind == "entity" and not t.object_is_entity:
            raise ValidationError(f"谓词 {t.predicate} 的宾语必须是实体", {"predicate": t.predicate})
        if spec.object_kind == "literal" and t.object_is_entity:
            raise ValidationError(f"谓词 {t.predicate} 的宾语必须是字面量", {"predicate": t.predicate})


DEFAULT_REGISTRY = PredicateRegistry()
