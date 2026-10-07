"""Foundry VTT 模组（P2，10-export.md §4.5）：zip = ``module.json`` + ``packs-src/journal/*.json`` +
``packs-src/actors/*.json`` + ``README-INSTALL.md``。不产出 Scene；Actor 无数值（Q-011）。"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import zipfile
from html import escape
from typing import Any, ClassVar

from fireside_export.domain.job import ExportOptions
from fireside_export.domain.ports import Artifact, ExchangeDocument
from fireside_export.domain.tree import RenderTree, Section
from fireside_export.renderers.common import ascii_slug, slug
from fireside_export.renderers.html import _section_html  # noqa: PLC2701 - 同包复用
from fireside_export.templates import strings

logger = logging.getLogger(__name__)

OWNER_NONE = 0
OWNER_OBSERVER = 2
GENERATED_NOTE = "（含 AI 生成图像）"

README = """# 安装说明

本压缩包是 Foundry VTT 的模组源文件（packs-src 为 JSON 源）。

1. 安装 Foundry CLI：`npm install -g @foundryvtt/foundryvtt-cli`
2. 在解压目录中把源文件编成数据库：
   `fvtt package pack journal --in packs-src/journal --out packs`
   `fvtt package pack actors --in packs-src/actors --out packs`
3. 把整个目录放进 Foundry 的 `Data/modules/<模组 id>/`，重启后在"附加模组"中启用。

主持人专用的页面只对 GM 可见。
"""


def _fid(seed: str) -> str:
    """Foundry 文档 id：16 位字母数字。"""
    h = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    n = int(h, 16)
    out = []
    for _ in range(16):
        n, r = divmod(n, len(alphabet))
        out.append(alphabet[r])
    return "".join(out)


def _split_layers(sec: Section) -> tuple[list[Section], list[Section]]:
    """把一节拆成（玩家可见部分，GM 部分）。"""
    player: list[Section] = []
    gm: list[Section] = []

    def walk(s: Section) -> None:
        if s.layer in ("gm_notes", "author_notes", "designer_notes"):
            gm.append(s)
            return
        player.append(
            Section(id=s.id, level=s.level, heading=s.heading, layer=s.layer, blocks=s.blocks, anchors=s.anchors)
        )
        for c in s.children:
            walk(c)

    walk(sec)
    return player, gm


def _html_of(sections: list[Section], locale: str, gm_title: str) -> str:
    out: list[str] = []
    for s in sections:
        _section_html(s, locale, out, gm_title, top=False)
    return "\n".join(out)


class FoundryRenderer:
    format: ClassVar[str] = "foundry"
    mime: ClassVar[str] = "application/zip"
    extension: ClassVar[str] = ".zip"
    is_async: ClassVar[bool] = True
    needs_tree: ClassVar[bool] = True

    async def render(self, doc: ExchangeDocument, tree: RenderTree | None, options: ExportOptions) -> Artifact:
        """序列化 / 压缩是 CPU 与阻塞操作：放进线程，不占事件循环。"""
        return await asyncio.to_thread(self.render_sync, doc, tree, options)

    def render_sync(self, doc: ExchangeDocument, tree: RenderTree | None, options: ExportOptions) -> Artifact:
        if tree is None:
            raise ValueError(f"{self.format} renderer needs a render tree")
        s = strings(options.locale)
        world = doc.get("world") or {}
        assets = {a["id"]: a for a in doc.get("assets") or ()}
        has_generated = any((a.get("provenance") or {}).get("kind") == "generated" for a in assets.values())
        module_id = ascii_slug(str(world.get("name", "")), default="fireside-" + str(doc.get("id", "")).lower()[-10:])
        description = str(world.get("description") or tree.title)
        if has_generated:
            description += GENERATED_NOTE
        manifest: dict[str, Any] = {  # Foundry module.json：开放 JSON 对象
            "id": module_id,
            "title": tree.title,
            "description": description,
            "version": "1.0.0",
            "compatibility": {"minimum": 11},
            "packs": [
                {"name": "journal", "label": tree.title, "path": "packs/journal", "type": "JournalEntry"},
                {"name": "actors", "label": s["kind.character"], "path": "packs/actors", "type": "Actor"},
            ],
        }
        buf = io.BytesIO()
        n_journal = n_actor = 0
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("module.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            for i, sec in enumerate(tree.sections):
                journal_id = _fid(sec.id)
                player, gm = _split_layers(sec)
                pages = []
                if player:
                    pages.append(
                        {
                            "_id": _fid(sec.id + ":player"),
                            "_key": f"!journal.pages!{journal_id}.{_fid(sec.id + ':player')}",
                            "name": sec.heading or tree.title,
                            "type": "text",
                            "text": {"content": _html_of(player, options.locale, s["gm_notes"]), "format": 1},
                            "ownership": {"default": OWNER_OBSERVER},
                            "sort": 0,
                        }
                    )
                if gm:
                    pages.append(
                        {
                            "_id": _fid(sec.id + ":gm"),
                            "_key": f"!journal.pages!{journal_id}.{_fid(sec.id + ':gm')}",
                            "name": s["gm_notes"],
                            "type": "text",
                            "text": {"content": _html_of(gm, options.locale, s["gm_notes"]), "format": 1},
                            "ownership": {"default": OWNER_NONE},
                            "sort": 1,
                        }
                    )
                entry = {
                    "_id": journal_id,
                    "_key": f"!journal!{journal_id}",
                    "name": sec.heading or tree.title,
                    "pages": pages,
                    "sort": i * 100,
                    "ownership": {"default": OWNER_OBSERVER},
                    "flags": {"fireside": {"section": sec.id}},
                }
                zf.writestr(
                    f"packs-src/journal/{i:03d}-{_fid(sec.id)}.json", json.dumps(entry, ensure_ascii=False, indent=2)
                )
                n_journal += 1
            for e in doc.get("entities") or ():
                if e.get("kind") != "character":
                    continue
                img = None
                av = e.get("avatar")
                if av and av in assets:
                    img = assets[av].get("filename")
                actor = {
                    "_id": _fid(e["id"]),
                    "_key": f"!actors!{_fid(e['id'])}",
                    "name": e["name"],
                    "type": "npc",
                    "img": img,
                    "system": {"details": {"biography": {"value": f"<p>{escape(e.get('summary') or '')}</p>"}}},
                    "flags": {"fireside": {"entity_id": e["id"]}},
                }
                zf.writestr(f"packs-src/actors/{_fid(e['id'])}.json", json.dumps(actor, ensure_ascii=False, indent=2))
                n_actor += 1
            zf.writestr("README-INSTALL.md", README)
        logger.info(
            "foundry rendered export=%s journal=%d actors=%d generated_assets=%s",
            doc.get("id"),
            n_journal,
            n_actor,
            has_generated,
        )
        return Artifact(mime=self.mime, filename=f"{slug(tree.title)}-foundry{self.extension}", data=buf.getvalue())
