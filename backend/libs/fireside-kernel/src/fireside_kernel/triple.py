"""结构化三元组的形状（03-domain-model.md §10）。

谓词是否在受控词表由 world 的 ``PredicateRegistry`` 校验；这里只定义形状并做形状校验，
因此 channel 等不依赖 world 的上下文也能使用。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fireside_kernel.errors import ValidationError
from fireside_kernel.ids import EntityId
from fireside_kernel.text import normalize_statement


@dataclass(frozen=True, kw_only=True)
class Triple:
    subject: EntityId
    predicate: str
    # 实体宾语为 ``ent_…`` 字符串；字面量宾语为 ``{"literal": "…"}``
    object: EntityId | dict[str, str]
    qualifier: str | None = None

    @property
    def object_is_entity(self) -> bool:
        return isinstance(self.object, str)

    @property
    def object_entity(self) -> EntityId | None:
        return self.object if isinstance(self.object, str) else None

    @property
    def object_literal(self) -> str | None:
        return self.object.get("literal") if isinstance(self.object, dict) else None

    def object_key(self) -> str:
        if isinstance(self.object, str):
            return self.object
        return "lit:" + normalize_statement(self.object.get("literal", ""))

    def key(self) -> tuple[str, str, str, str]:
        return (self.subject, self.predicate, self.object_key(), self.qualifier or "")

    def to_dict(self) -> dict[str, Any]:
        return {
            "subject": self.subject,
            "predicate": self.predicate,
            "object": self.object,
            "qualifier": self.qualifier,
        }

    @staticmethod
    def from_dict(d: dict[str, Any] | None) -> Triple | None:
        if not d:
            return None
        return Triple(subject=d["subject"], predicate=d["predicate"], object=d["object"], qualifier=d.get("qualifier"))


def validate_triple_shape(t: Triple) -> None:
    """只校验形状：主语为实体 id，谓词非空，宾语为实体 id 或 ``{literal}``。"""
    if not t.subject or not t.subject.startswith("ent_"):
        raise ValidationError("三元组主语必须是实体", {"subject": t.subject})
    if not t.predicate:
        raise ValidationError("三元组谓词不能为空")
    if isinstance(t.object, str):
        if not t.object.startswith("ent_"):
            raise ValidationError("三元组宾语必须是实体或字面量", {"object": t.object})
    elif not isinstance(t.object, dict) or not isinstance(t.object.get("literal"), str):
        raise ValidationError("三元组字面量宾语格式不正确", {"object": t.object})
