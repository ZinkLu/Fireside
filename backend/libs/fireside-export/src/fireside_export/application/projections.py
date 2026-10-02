"""两种投影：模组（世界层出生值）与剧本（一条平行线的已定稿血统）（10-export.md §4.2 / §4.3）。

``build_module_document`` / ``build_script_document`` 是纯函数：输入是查询结果（``ModuleInputs`` /
``ScriptInputs``），输出交换文档 dict。``gather_module`` / ``gather_script`` 在给定 uow 内取齐输入
（组合根应使用只读 uow，WAL 快照保证一致）。结构决策零模型调用。
"""

from __future__ import annotations

import logging
import mimetypes
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field, is_dataclass
from datetime import datetime
from typing import Any

from fireside_channel.domain.model import Channel, Event, Seat, SubChannel
from fireside_kernel.clock import iso
from fireside_kernel.errors import NotFound
from fireside_timeline.domain.model import Act, Branch
from fireside_world.application.queries import module_facts_query
from fireside_world.domain.model import Entity, Fact, FactTermination, World

from fireside_export.domain.job import ExportOptions, IncludeMedia
from fireside_export.domain.ports import ExchangeDocument
from fireside_export.schema import EXCHANGE_VERSION

logger = logging.getLogger(__name__)

APP_NAME = "fireside"
DEFAULT_VERSION = "0.2.0"

_EXT_BY_MIME = {
    "image/webp": ".webp",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/svg+xml": ".svg",
    "audio/mpeg": ".mp3",
    "audio/ogg": ".ogg",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/webm": ".webm",
    "audio/mp4": ".m4a",
    "audio/flac": ".flac",
}


# ====================================================================== 输入
@dataclass(frozen=True, kw_only=True)
class BornInfo:
    act_depth: int | None
    branch_name: str | None


@dataclass(frozen=True, kw_only=True)
class FactOnLineage:
    fact: Fact
    born_depth: int | None = None
    terminated_at_depth: int | None = None


@dataclass(frozen=True, kw_only=True)
class ModuleInputs:
    world: World
    entities: Sequence[Entity]
    facts: Sequence[Fact]  # 已是出生值（module_facts_query）
    born: Mapping[str, BornInfo] = field(default_factory=dict)
    assets: Sequence[Mapping[str, Any]] = ()


@dataclass(frozen=True, kw_only=True)
class ScriptInputs:
    world: World
    entities: Sequence[Entity]
    channel: Channel
    branch: Branch
    canon_branch_id: str | None
    seats: Sequence[Seat]
    lineage: Sequence[Act]  # 只含 committed，按深度升序
    records: Mapping[str, Mapping[str, Any]]  # act_records.export_view
    events: Sequence[Event]
    sub_channels: Sequence[SubChannel]
    facts: Sequence[FactOnLineage]
    born: Mapping[str, BornInfo] = field(default_factory=dict)
    annotations: Sequence[Mapping[str, Any]] = ()
    assets: Sequence[Mapping[str, Any]] = ()


# ====================================================================== 纯函数：设定在血统上的状态
def facts_on_lineage(
    facts: Sequence[Fact], terminations: Sequence[FactTermination], channel_id: str, lineage: Sequence[Act]
) -> list[FactOnLineage]:
    """f 入选 ⇔ ∃ X ∈ 血统: f ∈ effective_facts(W, C, X)（03 §11.2）；附 ``terminated_at_depth``。

    血统为空（从未定稿）时退化为"血统为空集"的生效集合：世界层且无全局终止。
    """
    depth = {a.id: a.depth for a in lineage}
    tip_depth = max(depth.values(), default=0)
    by_fact: dict[str, list[FactTermination]] = {}
    for t in terminations:
        by_fact.setdefault(t.fact_id, []).append(t)
    out: list[FactOnLineage] = []
    for f in facts:
        if f.layer == "channel":
            if f.channel_id != channel_id or f.born_act_id not in depth:
                continue
            born = depth[f.born_act_id]  # type: ignore[index]
        elif f.layer == "world":
            born = depth.get(f.born_act_id) if f.born_act_id else None
        else:  # pragma: no cover - 防御
            continue
        ts = by_fact.get(f.id, [])
        if any(t.act_id is None for t in ts):
            continue  # 全局终止：在任何幕都不生效
        term_depths = [depth[t.act_id] for t in ts if t.act_id in depth]  # type: ignore[index]
        term = min(term_depths) if term_depths else None
        start = born if (f.layer == "channel" and born is not None) else 1
        if term is not None and term <= start and tip_depth > 0:
            continue  # 生效区间为空
        if tip_depth == 0 and f.layer == "channel":
            continue
        out.append(FactOnLineage(fact=f, born_depth=born, terminated_at_depth=term))
    logger.debug("facts on lineage channel=%s acts=%d → %d", channel_id, len(lineage), len(out))
    return out


# ====================================================================== 纯函数：交换条目
def _profile(e: Entity) -> dict[str, Any] | None:
    if e.kind != "character" or e.profile is None:
        return None
    p = e.profile
    return {
        "persona": p.persona,
        "voice": p.voice,
        "motivation": p.motivation,
        "initial_beliefs": list(p.initial_beliefs),
        "play_notes": p.play_notes,
        "sheet": dict(p.sheet) if p.sheet else None,
    }


def to_exchange_entity(e: Entity, *, asset_ids: frozenset[str] = frozenset()) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": e.id,
        "kind": e.kind,
        "name": e.name,
        "aliases": list(e.aliases),
        "summary": e.summary,
        "attributes": dict(e.attributes),
    }
    if e.avatar_ref and e.avatar_ref in asset_ids:
        out["avatar"] = e.avatar_ref
    if e.status != "active":
        out["status"] = e.status
    prof = _profile(e)
    if prof is not None:
        out["profile"] = prof
    return out


def to_exchange_fact(
    f: Fact, *, born: BornInfo | None = None, terminated_at_depth: int | None = None, include_termination: bool = False
) -> dict[str, Any]:
    prov: dict[str, Any] = {"kind": f.provenance.kind, "author_role": f.provenance.author_role}
    if born is not None:
        prov["born"] = {"act_depth": born.act_depth, "branch_name": born.branch_name}
    if f.provenance.import_source_id or f.provenance.import_job_id:
        prov["import"] = {"source_id": f.provenance.import_source_id, "job_id": f.provenance.import_job_id}
    out: dict[str, Any] = {
        "id": f.id,
        "statement": f.statement,
        "structured": f.structured.to_dict() if f.structured else None,
        "layer": f.layer,
        "knowledge": {"scope": f.knowledge.scope, "known_by": list(f.knowledge.known_by)},
        "presentation": f.presentation,
        "provenance": prov,
        "tags": list(f.tags),
    }
    if include_termination:
        out["terminated_at_depth"] = terminated_at_depth
    return out


def _ext_for(mime: str) -> str:
    return _EXT_BY_MIME.get(mime) or mimetypes.guess_extension(mime or "") or ".bin"


def to_exchange_asset(a: Mapping[str, Any]) -> dict[str, Any]:
    """素材条目 = 30-contracts/03 §7；去掉内部 ``blob_ref``，补全 ``filename``。"""
    out = {k: v for k, v in a.items() if k != "blob_ref"}
    sha = str(out.get("sha256") or a.get("blob_ref") or "")
    out["sha256"] = sha
    out.setdefault("filename", f"assets/{sha}{_ext_for(str(out.get('mime', '')))}")
    out.setdefault("bindings", [])
    out.setdefault("tags", [])
    return out


def _world_block(w: World, assets: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {"id": w.id, "name": w.name, "description": w.description, "license_note": w.license_note}
    for a in assets:
        for b in a.get("bindings") or ():
            if b.get("target_kind") == "world" and b.get("target_id") == w.id and b.get("slot") in ("cover", None):
                out["cover"] = a["id"]
                return out
    return out


def _header(kind: str, export_id: str, generated_at: datetime, version: str) -> dict[str, Any]:
    return {
        "fireside_exchange": EXCHANGE_VERSION,
        "kind": kind,
        "id": export_id,
        "generated_at": iso(generated_at),
        "generator": {"app": APP_NAME, "version": version},
    }


def provenance_note(prose_polish: bool) -> str:
    if prose_polish:
        return "导出内容全部为查询结果；prose_polish=true；模型仅参与措辞，未参与导什么与分层的决定。"
    return "导出内容全部为查询结果；LLM 未参与结构决策。prose_polish=false"


# ====================================================================== 纯函数：模组
def build_module_document(
    inputs: ModuleInputs,
    *,
    export_id: str,
    options: ExportOptions,
    generated_at: datetime,
    version: str = DEFAULT_VERSION,
) -> ExchangeDocument:
    bad = [f.id for f in inputs.facts if f.layer != "world"]
    assert not bad, f"module facts must all be world layer: {bad}"
    assets = [to_exchange_asset(a) for a in inputs.assets]
    asset_ids = frozenset(a["id"] for a in assets)
    referenced: set[str] = set()
    for f in inputs.facts:
        if f.structured:
            referenced.add(f.structured.subject)
            if f.structured.object_entity:
                referenced.add(f.structured.object_entity)
        referenced.update(f.knowledge.known_by)
    entities = [
        to_exchange_entity(e, asset_ids=asset_ids)
        for e in inputs.entities
        if e.status == "active" or e.id in referenced
    ]
    doc: ExchangeDocument = _header("module", export_id, generated_at, version)
    doc["world"] = _world_block(inputs.world, assets)
    doc["entities"] = entities
    if assets:
        doc["assets"] = assets
    doc["facts"] = [to_exchange_fact(f, born=inputs.born.get(f.born_act_id or "")) for f in inputs.facts]
    doc["provenance_note"] = provenance_note(options.prose_polish)
    logger.info(
        "module document built export=%s world=%s entities=%d facts=%d assets=%d",
        export_id,
        inputs.world.id,
        len(entities),
        len(doc["facts"]),
        len(assets),
    )
    return doc


# ====================================================================== 纯函数：剧本
def _author(e: Event, seat_entity: Mapping[str, str | None]) -> dict[str, Any]:
    if e.author.kind == "seat":
        ent = seat_entity.get(e.author.seat_id or "")
        if ent:
            return {"kind": "seat", "entity_id": ent}
        return {"kind": "driver"}
    return {"kind": e.author.kind}


def _summary_block(summary: Mapping[str, Any] | None, adopted: list[str]) -> dict[str, Any]:
    s = summary or {}
    return {
        "achievement": list(s.get("achievement") or []),
        "deviations": list(s.get("deviations") or []),
        "candidates_adopted": adopted,
    }


def _usage_block(usage: Mapping[str, Any] | None) -> dict[str, Any]:
    u = usage or {}
    return {
        "tokens_in": int(u.get("tokens_in") or 0),
        "tokens_out": int(u.get("tokens_out") or 0),
        "cost_usd_micros": int(u.get("cost_usd_micros") or 0),
    }


def _direction_block(d: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not d or not d.get("text"):
        return None
    out: dict[str, Any] = {"text": d["text"], "granularity": d.get("granularity") or "intent"}
    return out


def _scene_block(act: Act, assets: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    sc = act.scene
    out: dict[str, Any] = {
        "time": sc.time if sc else None,
        "setting": sc.setting if sc else None,
        "place": sc.place if sc else None,
    }
    for a in assets:
        for b in a.get("bindings") or ():
            if b.get("target_kind") == "act" and b.get("target_id") == act.id:
                slot = b.get("slot")
                if slot in ("scene", "image") and "image" not in out:
                    out["image"] = a["id"]
                elif slot in ("bgm", "ambience") and "bgm" not in out:
                    out["bgm"] = a["id"]
    if sc is None and len(out) == 3:
        return None
    return out


def build_script_document(
    inputs: ScriptInputs,
    *,
    export_id: str,
    options: ExportOptions,
    generated_at: datetime,
    version: str = DEFAULT_VERSION,
) -> ExchangeDocument:
    ch = inputs.channel
    lin_ids = [a.id for a in inputs.lineage]
    assets = [to_exchange_asset(a) for a in inputs.assets]
    asset_ids = frozenset(a["id"] for a in assets)
    seat_entity: dict[str, str | None] = {s.id: s.entity_id for s in inputs.seats}
    subs = {s.id: s for s in inputs.sub_channels}

    doc: ExchangeDocument = _header("script", export_id, generated_at, version)
    doc["world"] = _world_block(inputs.world, assets)
    doc["entities"] = [
        to_exchange_entity(e, asset_ids=asset_ids)
        for e in inputs.entities
        if e.status == "active" or e.id in set(seat_entity.values())
    ]
    if assets:
        doc["assets"] = assets
    doc["facts"] = [
        to_exchange_fact(
            x.fact,
            born=inputs.born.get(x.fact.born_act_id or ""),
            terminated_at_depth=x.terminated_at_depth,
            include_termination=True,
        )
        for x in inputs.facts
    ]
    doc["channel"] = {
        "id": ch.id,
        "title": ch.title,
        "preset": ch.permissions.preset,
        "permissions": asdict(ch.permissions),
    }
    doc["branch"] = {
        "id": inputs.branch.id,
        "name": inputs.branch.name,
        "is_canon": inputs.branch.id == inputs.canon_branch_id,
    }
    doc["seats"] = [
        {"id": s.id, "entity_id": s.entity_id, "occupant_kind": "driver" if s.role == "driver" else s.occupant.kind}
        for s in inputs.seats
    ]
    adopted_by_act: dict[str, list[str]] = {}
    for x in inputs.facts:
        if x.fact.born_act_id in set(lin_ids):
            adopted_by_act.setdefault(x.fact.born_act_id, []).append(x.fact.id)  # type: ignore[arg-type]
    events_by_act: dict[str, list[Event]] = {}
    for e in inputs.events:
        events_by_act.setdefault(e.act_id, []).append(e)

    acts_out: list[dict[str, Any]] = []
    skipped = 0
    for act in inputs.lineage:
        rec = inputs.records.get(act.id) or {}
        out_events: list[dict[str, Any]] = []
        for e in sorted(events_by_act.get(act.id, []), key=lambda x: x.seq):
            if e.sub_channel_id is None:
                scope = "main"
            else:
                sub = subs.get(e.sub_channel_id)
                scope = sub.kind if sub else (e.sub_channel_kind or "private")
            if e.kind == "request":
                skipped += 1
                continue  # Agent 的开辟申请：只给驱动席的流程信息，不进剧本
            if scope == "ooc" and not options.include_ooc:
                skipped += 1
                continue
            if scope == "private" and not options.reveal_private_scenes and e.kind != "degraded_summary":
                skipped += 1
                continue
            if scope == "director" and not options.include_author_notes:
                skipped += 1
                continue
            out_events.append(
                {
                    "id": e.id,
                    "seq": e.seq,
                    "scope": scope,
                    "sub_channel_id": e.sub_channel_id,
                    "audience": [seat_entity[s] for s in e.audience_seat_ids if seat_entity.get(s)],
                    "author": _author(e, seat_entity),
                    "kind": e.kind,
                    "text": e.content.text,
                    "structured": e.content.structured.to_dict() if e.content.structured else None,
                }
            )
        acts_out.append(
            {
                "id": act.id,
                "depth": act.depth,
                "title": act.title,
                "scene": _scene_block(act, assets),
                "cast": list(rec.get("present_seat_ids") or []),
                "direction": _direction_block(rec.get("direction")) if options.include_author_notes else None,
                "events": out_events,
                "summary": _summary_block(rec.get("summary"), adopted_by_act.get(act.id, []))
                if options.include_author_notes
                else None,
                "usage": _usage_block(rec.get("usage")) if options.include_usage else None,
            }
        )
    doc["acts"] = acts_out
    doc["annotations"] = [dict(a) for a in inputs.annotations] if options.include_author_notes else []
    doc["provenance_note"] = provenance_note(options.prose_polish)
    logger.info(
        "script document built export=%s branch=%s acts=%d facts=%d events=%d skipped=%d",
        export_id,
        inputs.branch.id,
        len(acts_out),
        len(doc["facts"]),
        sum(len(a["events"]) for a in acts_out),
        skipped,
    )
    return doc


# ====================================================================== 取数（uow 内）
def optional_repo(uow: Any, name: str) -> Any | None:
    """取一个可能尚未实现的仓储（并行开发期：curation / media 的仓储模块可能还不存在）。"""
    try:
        return getattr(uow, name)
    except (AttributeError, ImportError) as exc:
        logger.warning("repository uow.%s unavailable (%s); treating as empty", name, exc)
        return None


def _born_map(uow: Any, act_ids: Sequence[str]) -> dict[str, BornInfo]:
    ids = [a for a in dict.fromkeys(act_ids) if a]
    if not ids:
        return {}
    acts = list(uow.acts.by_ids(ids))
    names: dict[str, str] = {}
    for bid in {a.branch_id for a in acts}:
        b = uow.branches.get(bid)
        if b is not None:
            names[bid] = b.name
    return {a.id: BornInfo(act_depth=a.depth, branch_name=names.get(a.branch_id)) for a in acts}


def _annotation_dict(a: Any) -> dict[str, Any]:
    d = asdict(a) if is_dataclass(a) and not isinstance(a, type) else dict(a)
    refs = d.get("refs") or {}
    if is_dataclass(refs) and not isinstance(refs, type):
        refs = asdict(refs)
    out = {
        "id": d.get("id"),
        "act_id": d.get("act_id"),
        "kind": d.get("kind", "note"),
        "text": d.get("text", ""),
        "status": d.get("status", "open"),
        "refs": {"event_ids": list(refs.get("event_ids") or []), "fact_ids": list(refs.get("fact_ids") or [])},
        "resolved_act_id": d.get("resolved_act_id"),
    }
    return out


def load_assets(
    uow: Any, world_id: str, include: IncludeMedia, *, act_ids: Sequence[str] = (), channel_id: str | None = None
) -> list[dict[str, Any]]:
    if include == "none":
        return []
    repo = optional_repo(uow, "media_assets")
    if repo is None or not hasattr(repo, "assets_for_export"):
        return []
    items = list(repo.assets_for_export(world_id, act_ids=list(act_ids), channel_id=channel_id, include=include))
    logger.debug("assets for export world=%s include=%s → %d", world_id, include, len(items))
    return [dict(a) for a in items]


def gather_module(uow: Any, world_id: str, *, include_media: IncludeMedia = "all") -> ModuleInputs:
    w = uow.worlds.get(world_id)
    if w is None:
        raise NotFound("world", world_id)
    facts = module_facts_query(uow, world_id)
    entities = list(uow.entities.list(world_id, include_archived=True))
    born = _born_map(uow, [f.born_act_id for f in facts if f.born_act_id])
    assets = load_assets(uow, world_id, include_media)
    return ModuleInputs(world=w, entities=entities, facts=facts, born=born, assets=assets)


def gather_script(uow: Any, branch_id: str, *, include_media: IncludeMedia = "all") -> ScriptInputs:
    from fireside_timeline.application.service import branch_lineage, get_branch

    branch = get_branch(uow, branch_id)
    ch = uow.channels.get(branch.channel_id)
    if ch is None:
        raise NotFound("channel", branch.channel_id)
    w = uow.worlds.get(ch.world_id)
    if w is None:
        raise NotFound("world", ch.world_id)
    lineage = [a for a in branch_lineage(uow, branch_id, committed_only=True) if a.status == "committed"]
    lin_ids = [a.id for a in lineage]
    timeline = uow.timelines.get(ch.id)
    facts = list(uow.facts.by_world(w.id, layer="world")) + list(
        uow.facts.by_world(w.id, layer="channel", channel_id=ch.id)
    )
    terms = list(uow.terminations.for_facts([f.id for f in facts]))
    fol = facts_on_lineage(facts, terms, ch.id, lineage)
    records = dict(uow.act_records.export_view(lin_ids)) if lin_ids else {}
    ann_repo = optional_repo(uow, "annotations")
    annotations: list[dict[str, Any]] = []
    if ann_repo is not None and hasattr(ann_repo, "for_acts") and lin_ids:
        annotations = [_annotation_dict(a) for a in ann_repo.for_acts(ch.id, lin_ids)]
    return ScriptInputs(
        world=w,
        entities=list(uow.entities.list(w.id, include_archived=True)),
        channel=ch,
        branch=branch,
        canon_branch_id=timeline.canon_branch_id if timeline else None,
        seats=list(uow.seats.by_channel(ch.id)),
        lineage=lineage,
        records=records,
        events=list(uow.events.by_acts(lin_ids)) if lin_ids else [],
        sub_channels=list(uow.sub_channels.by_acts(lin_ids)) if lin_ids else [],
        facts=fol,
        born=_born_map(uow, [x.fact.born_act_id for x in fol if x.fact.born_act_id]),
        annotations=annotations,
        assets=load_assets(uow, w.id, include_media, act_ids=lin_ids, channel_id=ch.id),
    )
