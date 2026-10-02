"""Markdown 渲染（10-export.md §4.5）：boxed → 引用块；GM notes → ``<details>``；作者备注 → ``> ▸``；
锚点 → HTML 注释 ``<!-- fact:fct_… -->``（渲染后不可见）。"""

from __future__ import annotations

import logging
from typing import ClassVar

from fireside_export.domain.job import ExportOptions
from fireside_export.domain.ports import Artifact, ExchangeDocument
from fireside_export.domain.tree import (
    Action,
    Anchor,
    Block,
    ListBlock,
    Narration,
    Paragraph,
    Quote,
    RenderTree,
    SceneHeader,
    Section,
    Speech,
    StageCue,
    Table,
)
from fireside_export.renderers.common import scene_line, slug
from fireside_export.templates import strings

logger = logging.getLogger(__name__)


def anchor_comment(anchors: tuple[Anchor, ...]) -> str:
    return " ".join(f"<!-- {a.kind}:{a.id} -->" for a in dict.fromkeys(anchors))


def _speech_text(text: str) -> str:
    t = text.strip()
    return t if t.startswith(("「", "“", '"')) else f"「{t}」"


def _block_lines(b: Block, locale: str) -> list[str]:
    if isinstance(b, SceneHeader):
        line = scene_line(b, strings(locale))
        return [f"**{line}**", anchor_comment(b.anchors)] if line else []
    if isinstance(b, Narration):
        return [f"*{b.text.strip()}* {anchor_comment(b.anchors)}"]
    if isinstance(b, Speech):
        return [f"**{b.speaker}**：{_speech_text(b.text)} {anchor_comment(b.anchors)}"]
    if isinstance(b, Action):
        return [f"{b.actor} {b.text.strip()} {anchor_comment(b.anchors)}"]
    if isinstance(b, StageCue):
        return [f"〔{b.text.strip()}〕 {anchor_comment(b.anchors)}"]
    if isinstance(b, Paragraph):
        label = f"**{b.label}**：" if b.label else ""
        return [f"{label}{b.text.strip()} {anchor_comment(b.anchors)}"]
    if isinstance(b, Quote):
        lines = [ln for ln in b.text.strip().splitlines() if ln.strip()]
        return [*lines[:-1], f"{lines[-1] if lines else ''} {anchor_comment(b.anchors)}"]
    if isinstance(b, ListBlock):
        return [f"- {it.text.strip()} {anchor_comment(it.anchors)}" for it in b.items]
    if isinstance(b, Table):
        if not b.rows:
            return []
        head, *rest = b.rows
        out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
        out += ["| " + " | ".join(r) + " |" for r in rest]
        out.append(anchor_comment(b.anchors))
        return out
    return []  # pragma: no cover


def _section_md(sec: Section, locale: str, out: list[str], gm_title: str) -> None:
    lvl = min(max(sec.level, 1), 6)
    if sec.layer == "gm_notes":
        out.append(f"<details><summary>{sec.heading or gm_title}</summary>")
        out.append("")
        for b in sec.blocks:
            out.extend(_block_lines(b, locale))
            out.append("")
        for c in sec.children:
            _section_md(c, locale, out, gm_title)
        out.append("</details>")
        out.append("")
        return
    if sec.heading:
        out.append(f"{'#' * lvl} {sec.heading}")
        if sec.anchors:
            out.append(anchor_comment(sec.anchors))
        out.append("")
    elif sec.anchors:
        out.append(anchor_comment(sec.anchors))
    for b in sec.blocks:
        lines = _block_lines(b, locale)
        if not lines:
            continue
        if sec.layer == "boxed":
            out.extend(f"> {ln}" if not ln.startswith("<!--") else ln for ln in lines)
        elif sec.layer == "author_notes":
            out.extend(f"> ▸ {ln}" if not ln.startswith("<!--") else ln for ln in lines)
        elif sec.layer == "designer_notes":
            out.extend(f"> {ln}" if not ln.startswith("<!--") else ln for ln in lines)
        else:
            out.extend(lines)
        out.append("")
    for c in sec.children:
        _section_md(c, locale, out, gm_title)


def render_markdown(tree: RenderTree, locale: str = "zh-CN") -> str:
    s = strings(locale)
    out = [f"# {tree.title}", ""]
    if tree.subtitle:
        out += [f"*{tree.subtitle}*", ""]
    for sec in tree.sections:
        _section_md(sec, locale, out, s["gm_notes"])
    text = "\n".join(out).rstrip() + "\n"
    return text


class MarkdownRenderer:
    format: ClassVar[str] = "markdown"
    mime: ClassVar[str] = "text/markdown; charset=utf-8"
    extension: ClassVar[str] = ".md"
    is_async: ClassVar[bool] = False
    needs_tree: ClassVar[bool] = True

    def render(self, doc: ExchangeDocument, tree: RenderTree | None, options: ExportOptions) -> Artifact:
        assert tree is not None
        data = render_markdown(tree, options.locale).encode("utf-8")
        logger.info("markdown rendered export=%s bytes=%d", doc.get("id"), len(data))
        return Artifact(mime=self.mime, filename=f"{slug(tree.title)}{self.extension}", data=data)
