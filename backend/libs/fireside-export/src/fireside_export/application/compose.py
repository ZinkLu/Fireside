"""Composer：ExchangeDocument → RenderTree（10-export.md §4.4 的层规则表）。纯函数，零模型调用。

末尾断言：除场次页头外，每个块都带锚点（V-4b）。
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Any

from fireside_kernel.text import act_no_zh

from fireside_export.domain.errors import ExportFailed
from fireside_export.domain.job import ExportOptions
from fireside_export.domain.ports import ExchangeDocument
from fireside_export.domain.tree import (
    Action,
    Anchor,
    Block,
    Layer,
    ListBlock,
    ListItem,
    Narration,
    Paragraph,
    Quote,
    RenderTree,
    SceneHeader,
    Section,
    Speech,
    StageCue,
    TreeMeta,
    unanchored_blocks,
)
from fireside_export.templates import strings

logger = logging.getLogger(__name__)

KIND_ORDER = ("character", "place", "item", "faction", "concept")


def _a(kind: str, id_: str) -> Anchor:
    return Anchor(kind=kind, id=id_)  # type: ignore[arg-type]


class _Ids:
    def __init__(self, prefix: str) -> None:
        self.prefix = prefix
        self.n = 0

    def __call__(self, hint: str = "") -> str:
        self.n += 1
        return f"{self.prefix}-{self.n}" + (f"-{hint}" if hint else "")


def _entity_names(doc: Mapping[str, Any]) -> dict[str, str]:
    return {e["id"]: e["name"] for e in doc.get("entities") or ()}


def _profile_blocks(e: Mapping[str, Any], s: Mapping[str, str]) -> list[Block]:
    prof = e.get("profile") or {}
    anchors = (_a("entity", e["id"]),)
    out: list[Block] = []
    for key in ("persona", "voice", "motivation"):
        if prof.get(key):
            out.append(Paragraph(text=str(prof[key]), anchors=anchors, label=s[key]))
    beliefs = [b for b in prof.get("initial_beliefs") or () if b]
    if beliefs:
        out.append(ListBlock(items=tuple(ListItem(text=b, anchors=anchors) for b in beliefs), anchors=anchors))
        out.insert(len(out) - 1, Paragraph(text=s["initial_beliefs"], anchors=anchors, label=None))
    if prof.get("play_notes"):
        out.append(Paragraph(text=str(prof["play_notes"]), anchors=anchors, label=s["play_notes"]))
    sheet = prof.get("sheet") or {}
    if sheet:
        txt = "；".join(f"{k}：{v}" for k, v in sheet.items())
        out.append(Paragraph(text=txt, anchors=anchors, label=s["sheet"]))
    return out


# ====================================================================== 模组
def _compose_module(doc: ExchangeDocument, options: ExportOptions, s: Mapping[str, str]) -> RenderTree:
    sid = _Ids("m")
    world = doc["world"]
    w_anchor = (_a("world", world["id"]),)
    sections: list[Section] = []
    if world.get("license_note"):
        sections.append(
            Section(
                id=sid("license"),
                level=2,
                heading=s["license"],
                layer="body",
                blocks=(Paragraph(text=world["license_note"], anchors=w_anchor),),
            )
        )
    overview: list[Block] = []
    if world.get("description"):
        overview.append(Paragraph(text=world["description"], anchors=w_anchor))
    if not doc.get("facts") and not doc.get("entities"):
        overview.append(Paragraph(text=s["empty_module"], anchors=w_anchor))
    if overview:
        sections.append(
            Section(id=sid("overview"), level=2, heading=s["overview"], layer="body", blocks=tuple(overview))
        )

    entities = list(doc.get("entities") or ())
    ent_ids = {e["id"] for e in entities}
    facts_by_subject: dict[str, list[Mapping[str, Any]]] = {}
    other: list[Mapping[str, Any]] = []
    for f in doc.get("facts") or ():
        st = f.get("structured")
        if st and st.get("subject") in ent_ids:
            facts_by_subject.setdefault(st["subject"], []).append(f)
        else:
            other.append(f)

    for kind in KIND_ORDER:
        group = [e for e in entities if e["kind"] == kind]
        if not group:
            continue
        children: list[Section] = []
        for e in group:
            ea = (_a("entity", e["id"]),)
            heading = e["name"] + (s["archived"] if e.get("status") == "archived" else "")
            boxed: list[Block] = []
            lines = [e.get("summary") or ""]
            if e.get("aliases"):
                lines.append(f"{s['aliases']}：{s['list_sep'].join(e['aliases'])}")
            text = "\n".join(x for x in lines if x)
            if text:
                boxed.append(Quote(text=text, anchors=ea))
            gm: list[Block] = list(_profile_blocks(e, s))
            for f in facts_by_subject.get(e["id"], []):
                fa = (_a("fact", f["id"]),)
                if f.get("presentation") == "gm_notes":
                    gm.append(Paragraph(text=f["statement"], anchors=fa))
                else:
                    boxed.append(Quote(text=f["statement"], anchors=fa))
            sub: list[Section] = []
            if boxed:
                sub.append(Section(id=sid("boxed"), level=4, heading=None, layer="boxed", blocks=tuple(boxed)))
            if gm and options.gm_notes:
                sub.append(Section(id=sid("gm"), level=4, heading=s["gm_notes"], layer="gm_notes", blocks=tuple(gm)))
            children.append(
                Section(id=sid(e["id"]), level=3, heading=heading, layer="body", children=tuple(sub), anchors=ea)
            )
        sections.append(
            Section(id=sid(kind), level=2, heading=s[f"kind.{kind}"], layer="body", children=tuple(children))
        )

    if other:
        groups: dict[str, list[Mapping[str, Any]]] = {}
        for f in other:
            tags = f.get("tags") or []
            groups.setdefault(tags[0] if tags else s["untagged"], []).append(f)
        children = []
        for tag, fs in groups.items():
            boxed = [
                Quote(text=f["statement"], anchors=(_a("fact", f["id"]),))
                for f in fs
                if f.get("presentation") != "gm_notes"
            ]
            gm = [
                Paragraph(text=f["statement"], anchors=(_a("fact", f["id"]),))
                for f in fs
                if f.get("presentation") == "gm_notes"
            ]
            sub = []
            if boxed:
                sub.append(Section(id=sid("boxed"), level=4, heading=None, layer="boxed", blocks=tuple(boxed)))
            if gm and options.gm_notes:
                sub.append(Section(id=sid("gm"), level=4, heading=s["gm_notes"], layer="gm_notes", blocks=tuple(gm)))
            if sub:
                children.append(Section(id=sid("tag"), level=3, heading=tag, layer="body", children=tuple(sub)))
        if children:
            sections.append(
                Section(id=sid("other"), level=2, heading=s["other_settings"], layer="body", children=tuple(children))
            )

    index_items = [
        ListItem(text=f["statement"], anchors=(_a("fact", f["id"]),))
        for f in doc.get("facts") or ()
        if f.get("presentation") != "gm_notes"  # 索引在正文层：只列读者可见的设定
    ]
    if index_items:
        sections.append(
            Section(
                id=sid("index"),
                level=2,
                heading=s["appendix_index"],
                layer="body",
                blocks=(ListBlock(items=tuple(index_items)),),
            )
        )
    return RenderTree(
        title=s["module_title"].format(world=world["name"]),
        meta=TreeMeta(kind="module", world=world["name"], generated_at=str(doc.get("generated_at") or "")),
        sections=tuple(sections),
    )


# ====================================================================== 剧本
def _join_names(names: Sequence[str], s: Mapping[str, str]) -> str:
    names = [n for n in names if n]
    if not names:
        return s["someone"]
    if len(names) == 1:
        return names[0]
    return s["list_sep"].join(names[:-1]) + s["joiner"] + names[-1]


def _event_block(e: Mapping[str, Any], names: Mapping[str, str], s: Mapping[str, str]) -> Block:
    anchors = (_a("event", e["id"]),)
    kind = e["kind"]
    text = e.get("text") or ""
    author = e.get("author") or {}
    who = names.get(author.get("entity_id") or "", s["someone"])
    if kind == "speech":
        return Speech(speaker=who, text=text, anchors=anchors)
    if kind == "action":
        return Action(actor=who, text=text, anchors=anchors)
    if kind == "narration":
        return Narration(text=text, anchors=anchors)
    if kind in ("degraded_summary", "adjudication_result", "system"):
        return StageCue(text=text.strip().removeprefix("〔").removesuffix("〕"), anchors=anchors)
    return Paragraph(text=text, anchors=anchors)


_SCOPE_LAYER: dict[str, Layer] = {
    "main": "body",
    "private": "body",
    "director": "author_notes",
    "adjudication": "gm_notes",
    "ooc": "designer_notes",
}


def _act_section(
    act: Mapping[str, Any],
    doc: ExchangeDocument,
    options: ExportOptions,
    s: Mapping[str, str],
    names: Mapping[str, str],
    annotations: Sequence[Mapping[str, Any]],
    sid: _Ids,
) -> Section:
    aa = (_a("act", act["id"]),)
    num = act_no_zh(int(act["depth"]))
    heading = s["act_heading"].format(act=num, title=act["title"]) if act.get("title") else num
    scene = act.get("scene") or {}
    header = SceneHeader(
        depth=int(act["depth"]),
        title=act.get("title"),
        time=scene.get("time"),
        place=scene.get("place"),
        setting=scene.get("setting"),
        anchors=aa,
    )
    children: list[Section] = []
    d = act.get("direction")
    if d and d.get("text") and options.include_author_notes:
        children.append(
            Section(
                id=sid("direction"),
                level=3,
                heading=s["direction"],
                layer="author_notes",
                blocks=(Paragraph(text=d["text"], anchors=aa),),
            )
        )
    # 连续同一场次（scope + 子场）的事件合成一节，保持幕内顺序
    run: list[Mapping[str, Any]] = []
    run_key: tuple[str, str | None] | None = None

    def flush() -> None:
        if not run or run_key is None:
            return
        scope, _sub = run_key
        layer = _SCOPE_LAYER.get(scope, "body")
        blocks = tuple(_event_block(e, names, s) for e in run)
        if scope == "private":
            members: list[str] = []
            for e in run:
                for ent in e.get("audience") or ():
                    if ent not in members:
                        members.append(ent)
            heading_ = s["private_scene"].format(names=_join_names([names.get(m, "") for m in members], s))
        elif scope == "main":
            heading_ = s["back_on_stage"] if groups_emitted else None
        else:
            heading_ = s[{"director": "director", "adjudication": "adjudication", "ooc": "designer_notes"}[scope]]
        children.append(Section(id=sid(scope), level=3, heading=heading_, layer=layer, blocks=blocks))
        groups_emitted.append(scope)

    groups_emitted: list[str] = []
    for e in act.get("events") or ():
        key = (e["scope"], e.get("sub_channel_id"))
        if key != run_key:
            flush()
            run = []
            run_key = key
        run.append(e)
    flush()

    summ = act.get("summary")
    if summ and options.include_author_notes:
        items: list[ListItem] = []
        for x in summ.get("achievement") or ():
            st = s.get(f"status.{x.get('status')}", "")
            items.append(ListItem(text=f"{s['achievement']}：{x.get('goal', '')}（{st}）", anchors=aa))
        for x in summ.get("deviations") or ():
            k = s.get(f"deviation.{x.get('kind')}", s["deviation"])
            items.append(ListItem(text=f"{k}：{x.get('text', '')}", anchors=aa))
        stmt = {f["id"]: f["statement"] for f in doc.get("facts") or ()}
        for fid in summ.get("candidates_adopted") or ():
            if fid in stmt:
                items.append(ListItem(text=f"{s['adopted']}：{stmt[fid]}", anchors=(_a("fact", fid),)))
        if items:
            children.append(
                Section(
                    id=sid("summary"),
                    level=3,
                    heading=s["summary"],
                    layer="author_notes",
                    blocks=(ListBlock(items=tuple(items)),),
                )
            )
    if annotations and options.include_author_notes:
        blocks2 = tuple(
            Paragraph(text=a.get("text") or "", anchors=(_a("annotation", a["id"]),))
            for a in annotations
            if a.get("text")
        )
        if blocks2:
            children.append(
                Section(id=sid("threads"), level=3, heading=s["threads"], layer="author_notes", blocks=blocks2)
            )
    return Section(
        id=sid(act["id"]),
        level=2,
        heading=heading,
        layer="body",
        blocks=(header,),
        children=tuple(children),
        anchors=aa,
    )


def _compose_script(doc: ExchangeDocument, options: ExportOptions, s: Mapping[str, str]) -> RenderTree:
    sid = _Ids("s")
    names = _entity_names(doc)
    world = doc["world"]
    ch = doc.get("channel") or {}
    br = doc.get("branch") or {}
    tpl = s["script_title_canon"] if br.get("is_canon") and br.get("name") != s["canon"] else s["script_title"]
    title = tpl.format(title=ch.get("title", ""), branch=br.get("name", ""))
    ents = {e["id"]: e for e in doc.get("entities") or ()}
    sections: list[Section] = []

    cast_items = []
    bios: list[Section] = []
    for seat in doc.get("seats") or ():
        e = ents.get(seat.get("entity_id") or "")
        if e is None:
            continue
        ea = (_a("entity", e["id"]),)
        text = e["name"] + (f" —— {e['summary']}" if e.get("summary") else "")
        cast_items.append(ListItem(text=text, anchors=ea))
        pb = _profile_blocks(e, s)
        if pb:
            bios.append(
                Section(id=sid("bio"), level=3, heading=e["name"], layer="author_notes", blocks=tuple(pb), anchors=ea)
            )
    if cast_items:
        sections.append(
            Section(
                id=sid("cast"), level=2, heading=s["cast"], layer="body", blocks=(ListBlock(items=tuple(cast_items)),)
            )
        )

    body_facts: list[Block] = []
    author_facts: list[Block] = []
    for f in doc.get("facts") or ():
        text = f["statement"]
        if f.get("terminated_at_depth"):
            text += s["no_longer_holds"].format(act=act_no_zh(int(f["terminated_at_depth"])))
        b = Paragraph(text=text, anchors=(_a("fact", f["id"]),))
        (author_facts if f.get("presentation") == "gm_notes" else body_facts).append(b)
    if body_facts or author_facts:
        sub = []
        if author_facts:
            sub.append(
                Section(
                    id=sid("facts-author"),
                    level=3,
                    heading=s["settings_author"],
                    layer="author_notes",
                    blocks=tuple(author_facts),
                )
            )
        sections.append(
            Section(
                id=sid("facts"),
                level=2,
                heading=s["settings"],
                layer="body",
                blocks=tuple(body_facts),
                children=tuple(sub),
            )
        )
    if bios and options.include_author_notes:
        sections.append(Section(id=sid("bios"), level=2, heading=s["bios"], layer="author_notes", children=tuple(bios)))

    anns_by_act: dict[str, list[Mapping[str, Any]]] = {}
    for a in doc.get("annotations") or ():
        anns_by_act.setdefault(a.get("act_id") or "", []).append(a)
    acts = list(doc.get("acts") or ())
    if not acts:
        sections.append(
            Section(
                id=sid("empty"),
                level=2,
                heading=None,
                layer="body",
                blocks=(Paragraph(text=s["empty_script"], anchors=(_a("world", world["id"]),)),),
            )
        )
    for act in acts:
        sections.append(_act_section(act, doc, options, s, names, anns_by_act.get(act["id"], []), sid))
    return RenderTree(
        title=title,
        subtitle=world["name"],
        meta=TreeMeta(kind="script", world=world["name"], generated_at=str(doc.get("generated_at") or "")),
        sections=tuple(sections),
    )


def compose_tree(doc: ExchangeDocument, options: ExportOptions) -> RenderTree:
    s = strings(options.locale)
    tree = _compose_script(doc, options, s) if doc.get("kind") == "script" else _compose_module(doc, options, s)
    bad = unanchored_blocks(tree)
    if bad:  # 缺陷信号：没有锚点的正文块不允许存在
        logger.error("render tree has unanchored blocks: %s", bad[:10])
        raise ExportFailed("可读层存在无法追溯来源的段落", {"blocks": [f"{a}:{b}" for a, b in bad[:20]]})
    logger.debug("render tree composed kind=%s sections=%d", doc.get("kind"), len(tree.sections))
    return tree
