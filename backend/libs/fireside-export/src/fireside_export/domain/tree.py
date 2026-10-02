"""RenderTree：可读层渲染的中间表示（10-export.md §2.4）。

所有可读层渲染器（Markdown / HTML / PDF / Foundry）都从同一棵树序列化，内容与锚点一致。
锚点种类在设计的 ``fact | event | entity`` 之外补充 ``world | act | annotation``：
世界概要、方向 / 总结、线头这些块同样需要指回库中记录（"没有锚点的正文块不允许存在"）。
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

Layer = Literal["body", "boxed", "gm_notes", "author_notes", "designer_notes"]
AnchorKind = Literal["fact", "event", "entity", "world", "act", "annotation"]


@dataclass(frozen=True, kw_only=True)
class Anchor:
    kind: AnchorKind
    id: str


@dataclass(frozen=True, kw_only=True)
class SceneHeader:
    depth: int
    title: str | None = None
    time: str | None = None
    place: str | None = None
    setting: str | None = None
    anchors: tuple[Anchor, ...] = ()


@dataclass(frozen=True, kw_only=True)
class Narration:
    text: str
    anchors: tuple[Anchor, ...]


@dataclass(frozen=True, kw_only=True)
class Speech:
    speaker: str
    text: str
    anchors: tuple[Anchor, ...]


@dataclass(frozen=True, kw_only=True)
class Action:
    actor: str
    text: str
    anchors: tuple[Anchor, ...]


@dataclass(frozen=True, kw_only=True)
class StageCue:
    text: str
    anchors: tuple[Anchor, ...]


@dataclass(frozen=True, kw_only=True)
class Paragraph:
    text: str
    anchors: tuple[Anchor, ...]
    label: str | None = None  # 可选的小标题（如"性格"）


@dataclass(frozen=True, kw_only=True)
class Quote:
    text: str
    anchors: tuple[Anchor, ...]


@dataclass(frozen=True, kw_only=True)
class ListItem:
    text: str
    anchors: tuple[Anchor, ...]


@dataclass(frozen=True, kw_only=True)
class ListBlock:
    items: tuple[ListItem, ...]
    anchors: tuple[Anchor, ...] = ()


@dataclass(frozen=True, kw_only=True)
class Table:
    rows: tuple[tuple[str, ...], ...]
    anchors: tuple[Anchor, ...]


Block = SceneHeader | Narration | Speech | Action | StageCue | Paragraph | Quote | ListBlock | Table

PROSE_BLOCKS = (Narration, Paragraph)


@dataclass(frozen=True, kw_only=True)
class Section:
    id: str
    level: int
    heading: str | None
    layer: Layer
    blocks: tuple[Block, ...] = ()
    children: tuple[Section, ...] = ()
    anchors: tuple[Anchor, ...] = ()  # 节本身指向的记录（实体节 → 实体；幕节 → 幕）


@dataclass(frozen=True, kw_only=True)
class TreeMeta:
    kind: str
    world: str
    generated_at: str


@dataclass(frozen=True, kw_only=True)
class RenderTree:
    title: str
    meta: TreeMeta
    sections: tuple[Section, ...] = ()
    subtitle: str | None = None


def walk_sections(sections: tuple[Section, ...]) -> Iterator[Section]:
    for s in sections:
        yield s
        yield from walk_sections(s.children)


def block_anchors(b: Block) -> tuple[Anchor, ...]:
    if isinstance(b, ListBlock):
        out = list(b.anchors)
        for it in b.items:
            out.extend(it.anchors)
        return tuple(out)
    return b.anchors


def iter_anchors(tree: RenderTree) -> Iterator[Anchor]:
    for s in walk_sections(tree.sections):
        yield from s.anchors
        for b in s.blocks:
            yield from block_anchors(b)


def unanchored_blocks(tree: RenderTree) -> list[tuple[str, str]]:
    """返回 (section id, block 类型名) 的列表：除场次页头外，每个块（及列表的每一项）都必须带锚点。"""
    bad: list[tuple[str, str]] = []
    for s in walk_sections(tree.sections):
        for b in s.blocks:
            if isinstance(b, SceneHeader):
                continue
            if isinstance(b, ListBlock):
                if not b.items or any(not it.anchors for it in b.items):
                    bad.append((s.id, "ListItem"))
                continue
            if not b.anchors:
                bad.append((s.id, type(b).__name__))
    return bad
