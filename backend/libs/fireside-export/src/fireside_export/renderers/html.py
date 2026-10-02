"""HTML 渲染（10-export.md §4.5）：自含单文件，内嵌打印 CSS；锚点为 ``data-fact-id`` / ``data-event-id`` /
``data-entity-id``（以及 ``data-world-id`` / ``data-act-id`` / ``data-annotation-id``）属性。"""

from __future__ import annotations

import asyncio
import logging
from html import escape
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

PRINT_CSS = """
@page { size: A4; margin: 18mm;
  @top-center { content: string(doc-title); font-size: 9pt; color: #888; }
  @bottom-center { content: counter(page) " / " counter(pages); font-size: 9pt; color: #888; } }
html { font-family: "Songti SC", "Noto Serif CJK SC", "Source Han Serif SC", serif; line-height: 1.75; color: #222; }
body { max-width: 46em; margin: 0 auto; padding: 2em 1.5em; counter-reset: page; }
h1 { string-set: doc-title content(); font-size: 1.8em; margin-bottom: 0.2em; }
h2 { font-size: 1.35em; margin-top: 1.8em; border-bottom: 1px solid #ddd; }
h3 { font-size: 1.15em; margin-top: 1.4em; }
.subtitle { color: #666; margin-top: 0; }
.boxed { border-left: 3px solid #444; padding: 0.2em 0 0.2em 1em; margin: 0.8em 0; background: #fafafa; }
.gm-notes { background: #f2f2f2; padding: 0.6em 1em; margin: 0.8em 0; break-inside: avoid; }
.gm-notes > .layer-title { font-weight: bold; font-size: 0.9em; color: #555; }
.author-notes { color: #666; margin-left: 2em; font-size: 0.95em; }
.designer-notes { color: #556; margin-left: 2em; font-style: italic; }
.stage-cue { text-align: center; color: #555; }
.narration { font-family: "Kaiti SC", "STKaiti", "KaiTi", serif; }
.speaker { font-weight: bold; }
.scene-header { font-weight: bold; letter-spacing: 0.1em; color: #333; }
section.act { break-before: page; }
.label { font-weight: bold; }
@media print { body { padding: 0; max-width: none; } }
"""

_LAYER_CLASS = {
    "body": "body",
    "boxed": "boxed",
    "gm_notes": "gm-notes",
    "author_notes": "author-notes",
    "designer_notes": "designer-notes",
}


def anchor_attrs(anchors: tuple[Anchor, ...]) -> str:
    by_kind: dict[str, list[str]] = {}
    for a in anchors:
        lst = by_kind.setdefault(a.kind, [])
        if a.id not in lst:
            lst.append(a.id)
    return "".join(f' data-{k}-id="{escape(" ".join(v))}"' for k, v in by_kind.items())


def _speech_text(text: str) -> str:
    t = text.strip()
    return t if t.startswith(("「", "“", '"')) else f"「{t}」"


def _block_html(b: Block, locale: str) -> str:
    if isinstance(b, SceneHeader):
        line = scene_line(b, strings(locale))
        return f'<p class="scene-header"{anchor_attrs(b.anchors)}>{escape(line)}</p>' if line else ""
    if isinstance(b, Narration):
        return f'<p class="narration"{anchor_attrs(b.anchors)}><em>{escape(b.text)}</em></p>'
    if isinstance(b, Speech):
        return (
            f'<p class="speech"{anchor_attrs(b.anchors)}><span class="speaker">{escape(b.speaker)}</span>：'
            f"{escape(_speech_text(b.text))}</p>"
        )
    if isinstance(b, Action):
        return f'<p class="action"{anchor_attrs(b.anchors)}>{escape(b.actor)} {escape(b.text)}</p>'
    if isinstance(b, StageCue):
        return f'<p class="stage-cue"{anchor_attrs(b.anchors)}>〔{escape(b.text)}〕</p>'
    if isinstance(b, Paragraph):
        label = f'<span class="label">{escape(b.label)}</span>：' if b.label else ""
        return f"<p{anchor_attrs(b.anchors)}>{label}{escape(b.text)}</p>"
    if isinstance(b, Quote):
        body = "<br>".join(escape(x) for x in b.text.splitlines())
        return f"<blockquote{anchor_attrs(b.anchors)}>{body}</blockquote>"
    if isinstance(b, ListBlock):
        items = "".join(f"<li{anchor_attrs(it.anchors)}>{escape(it.text)}</li>" for it in b.items)
        return f"<ul{anchor_attrs(b.anchors)}>{items}</ul>"
    if isinstance(b, Table):
        rows = "".join("<tr>" + "".join(f"<td>{escape(c)}</td>" for c in r) + "</tr>" for r in b.rows)
        return f"<table{anchor_attrs(b.anchors)}>{rows}</table>"
    return ""  # pragma: no cover


def _section_html(sec: Section, locale: str, out: list[str], gm_title: str, *, top: bool) -> None:
    classes = [_LAYER_CLASS.get(sec.layer, "body")]
    if top and any(a.kind == "act" for a in sec.anchors):
        classes.append("act")
    out.append(f'<section id="{escape(sec.id)}" class="{" ".join(classes)}"{anchor_attrs(sec.anchors)}>')
    lvl = min(max(sec.level, 1), 6)
    if sec.layer == "gm_notes":
        out.append(f'<div class="layer-title">{escape(sec.heading or gm_title)}</div>')
    elif sec.heading:
        out.append(f"<h{lvl}>{escape(sec.heading)}</h{lvl}>")
    for b in sec.blocks:
        h = _block_html(b, locale)
        if h:
            out.append(h)
    for c in sec.children:
        _section_html(c, locale, out, gm_title, top=False)
    out.append("</section>")


def render_html(tree: RenderTree, locale: str = "zh-CN") -> str:
    s = strings(locale)
    out = [
        "<!DOCTYPE html>",
        f'<html lang="{escape(locale)}">',
        "<head>",
        '<meta charset="utf-8">',
        f"<title>{escape(tree.title)}</title>",
        f"<style>{PRINT_CSS}</style>",
        "</head>",
        f'<body data-kind="{escape(tree.meta.kind)}">',
        f"<h1>{escape(tree.title)}</h1>",
    ]
    if tree.subtitle:
        out.append(f'<p class="subtitle">{escape(tree.subtitle)}</p>')
    for sec in tree.sections:
        _section_html(sec, locale, out, s["gm_notes"], top=True)
    out += ["</body>", "</html>"]
    return "\n".join(out) + "\n"


class HtmlRenderer:
    format: ClassVar[str] = "html"
    mime: ClassVar[str] = "text/html; charset=utf-8"
    extension: ClassVar[str] = ".html"
    is_async: ClassVar[bool] = False
    needs_tree: ClassVar[bool] = True

    async def render(self, doc: ExchangeDocument, tree: RenderTree | None, options: ExportOptions) -> Artifact:
        """序列化 / 压缩是 CPU 与阻塞操作：放进线程，不占事件循环。"""
        return await asyncio.to_thread(self.render_sync, doc, tree, options)

    def render_sync(self, doc: ExchangeDocument, tree: RenderTree | None, options: ExportOptions) -> Artifact:
        if tree is None:
            raise ValueError(f"{self.format} renderer needs a render tree")
        data = render_html(tree, options.locale).encode("utf-8")
        logger.info("html rendered export=%s bytes=%d", doc.get("id"), len(data))
        return Artifact(mime=self.mime, filename=f"{slug(tree.title)}{self.extension}", data=data)
