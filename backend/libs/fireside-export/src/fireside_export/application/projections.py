"""两种投影：模组（世界层出生值）与剧本（一条平行线的已定稿血统）（10-export.md §4.2 / §4.3）。

``build_module_document`` / ``build_script_document`` 是纯函数：输入是查询结果（``ModuleInputs`` /
``ScriptInputs``，全是有类型的领域对象 / 只读视图），输出交换文档（线上格式，JSON 对象）。
``ExportProjectionService.gather_module`` / ``gather_script`` 经仓储取齐输入（只读路径：不开写事务，WAL 快照保证一致）。
结构决策零模型调用。

交换条目是线上 JSON 对象（开放结构），这里统一写成 ``dict[str, Any]``（项目约定允许的开放 JSON 载荷）。
"""

from __future__ import annotations

import logging
import mimetypes
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, cast

from fireside_channel.domain.model import Channel, Event, Seat, SubChannel
from fireside_channel.domain.ports import ChannelRepository, EventRepository, SeatRepository, SubChannelRepository
from fireside_ioc import BaseService
from fireside_kernel.clock import iso
from fireside_kernel.errors import NotFound
from fireside_kernel.ids import (
    ActId,
    BranchId,
    ChannelId,
    EntityId,
    ExportId,
    FactId,
    MediaAssetId,
    SeatId,
    SubChannelId,
    WorkVersionId,
    WorldId,
)
from fireside_timeline.domain.model import Act, Branch
from fireside_timeline.domain.ports import ActRepository, BranchRepository, TimelineRepository
from fireside_world.domain.model import Entity, Fact, FactTermination, World
from fireside_world.domain.ports import EntityRepository, FactRepository, TerminationRepository, WorldRepository
from pydantic import BaseModel

from fireside_export.domain.job import ExportOptions, IncludeMedia
from fireside_export.domain.ports import (
    ActRecordReader,
    ActRecordView,
    AnnotationReader,
    AnnotationView,
    DirectionView,
    ExchangeDocument,
    ExportAssetView,
    MediaExportReader,
    SummaryView,
    UsageView,
)
from fireside_export.schema import EXCHANGE_VERSION

if TYPE_CHECKING:
    from fireside_timeline.application.service import TimelineService
    from fireside_world.application.queries import WorldQueryService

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
    born: Mapping[ActId, BornInfo] = field(default_factory=dict)
    assets: Sequence[ExportAssetView] = ()


@dataclass(frozen=True, kw_only=True)
class ScriptInputs:
    world: World
    entities: Sequence[Entity]
    channel: Channel
    branch: Branch
    canon_branch_id: BranchId | None
    seats: Sequence[Seat]
    lineage: Sequence[Act]  # 只含 committed，按深度升序
    records: Mapping[ActId, ActRecordView]  # act_records.by_ids（ActRecord）
    events: Sequence[Event]
    sub_channels: Sequence[SubChannel]
    facts: Sequence[FactOnLineage]
    born: Mapping[ActId, BornInfo] = field(default_factory=dict)
    annotations: Sequence[AnnotationView] = ()
    assets: Sequence[ExportAssetView] = ()


# ====================================================================== 纯函数：设定在血统上的状态
def facts_on_lineage(
    facts: Sequence[Fact], terminations: Sequence[FactTermination], channel_id: ChannelId, lineage: Sequence[Act]
) -> list[FactOnLineage]:
    """f 入选 ⇔ ∃ X ∈ 血统: f ∈ effective_facts(W, C, X)（03 §11.2）；附 ``terminated_at_depth``。

    血统为空（从未定稿）时退化为"血统为空集"的生效集合：世界层且无全局终止。
    """
    depth = {a.id: a.depth for a in lineage}
    tip_depth = max(depth.values(), default=0)
    by_fact: dict[FactId, list[FactTermination]] = {}
    for t in terminations:
        by_fact.setdefault(t.fact_id, []).append(t)
    out: list[FactOnLineage] = []
    for f in facts:
        if f.layer == "channel":
            if f.channel_id != channel_id or f.born_act_id is None or f.born_act_id not in depth:
                continue
            born: int | None = depth[f.born_act_id]
        elif f.layer == "world":
            born = depth.get(f.born_act_id) if f.born_act_id else None
        else:  # pragma: no cover - 防御
            continue
        ts = by_fact.get(f.id, [])
        if any(t.act_id is None for t in ts):
            continue  # 全局终止：在任何幕都不生效
        term_depths = [depth[t.act_id] for t in ts if t.act_id is not None and t.act_id in depth]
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


def to_exchange_entity(e: Entity, *, asset_ids: frozenset[MediaAssetId] = frozenset()) -> dict[str, Any]:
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


def to_jsonable(value: object) -> object:
    """dataclass / Pydantic / 映射 / 序列 → JSON 值（交换文档里透传的开放结构用，例如素材出处）。"""
    if value is None or isinstance(value, str | int | float | bool):
        return value
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: to_jsonable(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, Mapping):
        m = cast("Mapping[object, object]", value)
        return {str(k): to_jsonable(v) for k, v in m.items()}
    if isinstance(value, (list, tuple, set, frozenset)):  # noqa: UP038 - 联合类型写法会被 pyrefly 当成隐式 Any
        seq = cast("Iterable[object]", value)
        return [to_jsonable(v) for v in seq]
    if isinstance(value, datetime):
        return iso(value)
    return str(value)


def to_exchange_asset(a: ExportAssetView) -> dict[str, Any]:
    """素材条目 = 30-contracts/03 §7；不带内部 ``blob_ref``，缺 ``filename`` 时补全。"""
    sha = a.sha256 or a.blob_ref
    bindings: list[dict[str, Any]] = []
    for b in a.bindings:
        entry: dict[str, Any] = {
            "target_kind": b.target_kind,
            "target_id": b.target_id,
            "slot": b.slot,
            "sort_order": b.sort_order,
        }
        if b.knowledge is not None:
            entry["knowledge"] = {"scope": b.knowledge.scope, "known_by": list(b.knowledge.known_by)}
        bindings.append(entry)
    return {
        "id": a.id,
        "kind": a.kind,
        "role": a.role,
        "mime": a.mime,
        "sha256": sha,
        "size_bytes": a.size_bytes,
        "width": a.width,
        "height": a.height,
        "duration_ms": a.duration_ms,
        "filename": a.filename or f"assets/{sha}{_ext_for(a.mime)}",
        "title": a.title,
        "caption": a.caption,
        "tags": list(a.tags),
        "provenance": to_jsonable(a.provenance),
        "bindings": bindings,
    }


def _world_block(w: World, assets: Sequence[ExportAssetView]) -> dict[str, Any]:
    out: dict[str, Any] = {"id": w.id, "name": w.name, "description": w.description, "license_note": w.license_note}
    for a in assets:
        for b in a.bindings:
            if b.target_kind == "world" and b.target_id == w.id and (b.slot == "cover" or not b.slot):
                out["cover"] = a.id
                return out
    return out


def _header(kind: str, export_id: ExportId | WorkVersionId, generated_at: datetime, version: str) -> dict[str, Any]:
    return {
        "fireside_exchange": EXCHANGE_VERSION,
        "kind": kind,
        "id": export_id,
        "generated_at": iso(generated_at),
        "generator": {"app": APP_NAME, "version": version},
    }


def provenance_note(prose_polish: bool) -> str:
    if prose_polish:
        return "导出内容全部为查询结果；prose_polish=true；措辞由文字服务润色，未参与导什么与分层的决定。"
    return "导出内容全部为查询结果；prose_polish=false；文字服务未参与任何决策。"


# ====================================================================== 纯函数：模组
def build_module_document(
    inputs: ModuleInputs,
    *,
    export_id: ExportId | WorkVersionId,
    options: ExportOptions,
    generated_at: datetime,
    version: str = DEFAULT_VERSION,
) -> ExchangeDocument:
    bad = [f.id for f in inputs.facts if f.layer != "world"]
    if bad:
        raise ValueError(f"module facts must all be world layer: {bad}")
    assets = [to_exchange_asset(a) for a in inputs.assets]
    asset_ids = frozenset(a.id for a in inputs.assets)
    referenced: set[EntityId] = set()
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
    doc["world"] = _world_block(inputs.world, inputs.assets)
    doc["entities"] = entities
    if assets:
        doc["assets"] = assets
    doc["facts"] = [
        to_exchange_fact(f, born=inputs.born.get(f.born_act_id) if f.born_act_id is not None else None)
        for f in inputs.facts
    ]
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
def _author(e: Event, seat_entity: Mapping[SeatId, EntityId | None]) -> dict[str, Any]:
    if e.author.kind == "seat":
        ent = seat_entity.get(e.author.seat_id) if e.author.seat_id is not None else None
        if ent:
            return {"kind": "seat", "entity_id": ent}
        return {"kind": "driver"}
    return {"kind": e.author.kind}


def _summary_block(summary: SummaryView | None, adopted: list[FactId]) -> dict[str, Any]:
    achievement: list[dict[str, Any]] = []
    deviations: list[dict[str, Any]] = []
    if summary is not None:
        achievement = [
            {"goal": a.goal, "status": a.status, "evidence_event_ids": list(a.evidence_event_ids)}
            for a in summary.achievement
        ]
        deviations = [
            {
                "kind": d.kind,
                "text": d.text,
                "evidence_event_ids": list(d.evidence_event_ids),
                "disposition": d.disposition,
            }
            for d in summary.deviations
        ]
    return {"achievement": achievement, "deviations": deviations, "candidates_adopted": adopted}


def _usage_block(usage: UsageView | None) -> dict[str, Any]:
    if usage is None:
        return {"tokens_in": 0, "tokens_out": 0, "cost_usd_micros": 0}
    return {"tokens_in": usage.tokens_in, "tokens_out": usage.tokens_out, "cost_usd_micros": usage.cost_usd_micros}


def _direction_block(d: DirectionView | None) -> dict[str, Any] | None:
    if d is None or not d.text:
        return None
    return {"text": d.text, "granularity": d.granularity or "intent"}


def _annotation_block(a: AnnotationView) -> dict[str, Any]:
    return {
        "id": a.id,
        "act_id": a.act_id,
        "kind": a.kind,
        "text": a.text,
        "status": a.status,
        "refs": {"event_ids": list(a.refs.event_ids), "fact_ids": list(a.refs.fact_ids)},
        "resolved_act_id": a.resolved_act_id,
    }


def _scene_block(act: Act, assets: Sequence[ExportAssetView]) -> dict[str, Any] | None:
    sc = act.scene
    out: dict[str, Any] = {
        "time": sc.time if sc else None,
        "setting": sc.setting if sc else None,
        "place": sc.place if sc else None,
    }
    for a in assets:
        for b in a.bindings:
            if b.target_kind == "act" and b.target_id == act.id:
                if b.slot in ("scene", "image") and "image" not in out:
                    out["image"] = a.id
                elif b.slot in ("bgm", "ambience") and "bgm" not in out:
                    out["bgm"] = a.id
    if sc is None and len(out) == 3:
        return None
    return out


def _event_scope(e: Event, subs: Mapping[SubChannelId, SubChannel]) -> str:
    if e.sub_channel_id is None:
        return "main"
    sub = subs.get(e.sub_channel_id)
    return sub.kind if sub else (e.sub_channel_kind or "private")


def _event_excluded(e: Event, scope: str, options: ExportOptions) -> bool:
    """按导出选项决定事件是否不进剧本。"""
    if e.kind == "request":
        return True  # Agent 的开辟申请：只给驱动席的流程信息，不进剧本
    if scope == "ooc":
        return not options.include_ooc
    if scope == "private":
        return not options.reveal_private_scenes and e.kind != "degraded_summary"
    if scope == "director":
        return not options.include_author_notes
    return False


def build_script_document(
    inputs: ScriptInputs,
    *,
    export_id: ExportId | WorkVersionId,
    options: ExportOptions,
    generated_at: datetime,
    version: str = DEFAULT_VERSION,
) -> ExchangeDocument:
    ch = inputs.channel
    lin_ids = [a.id for a in inputs.lineage]
    assets = [to_exchange_asset(a) for a in inputs.assets]
    asset_ids = frozenset(a.id for a in inputs.assets)
    seat_entity: dict[SeatId, EntityId | None] = {s.id: s.entity_id for s in inputs.seats}
    subs = {s.id: s for s in inputs.sub_channels}

    doc: ExchangeDocument = _header("script", export_id, generated_at, version)
    doc["world"] = _world_block(inputs.world, inputs.assets)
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
            born=inputs.born.get(x.fact.born_act_id) if x.fact.born_act_id is not None else None,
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
    adopted_by_act: dict[ActId, list[FactId]] = {}
    lin_set = set(lin_ids)
    for x in inputs.facts:
        born_act = x.fact.born_act_id
        if born_act is not None and born_act in lin_set:
            adopted_by_act.setdefault(born_act, []).append(x.fact.id)
    events_by_act: dict[ActId, list[Event]] = {}
    for e in inputs.events:
        events_by_act.setdefault(e.act_id, []).append(e)

    acts_out: list[dict[str, Any]] = []
    skipped = 0
    for act in inputs.lineage:
        rec = inputs.records.get(act.id)
        out_events: list[dict[str, Any]] = []
        for e in sorted(events_by_act.get(act.id, []), key=lambda x: x.seq):
            scope = _event_scope(e, subs)
            if _event_excluded(e, scope, options):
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
                "scene": _scene_block(act, inputs.assets),
                "cast": list(rec.present_seat_ids) if rec else [],
                "direction": _direction_block(rec.direction if rec else None) if options.include_author_notes else None,
                "events": out_events,
                "summary": _summary_block(rec.summary if rec else None, adopted_by_act.get(act.id, []))
                if options.include_author_notes
                else None,
                "usage": _usage_block(rec.usage if rec else None) if options.include_usage else None,
            }
        )
    doc["acts"] = acts_out
    annotations: list[dict[str, Any]] = (
        [_annotation_block(a) for a in inputs.annotations] if options.include_author_notes else []
    )
    doc["annotations"] = annotations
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


# ====================================================================== 取数（只读，经仓储）
class ExportProjectionService(BaseService):
    """经仓储与 world / timeline 的查询取齐投影输入（只读路径：不开写事务，WAL 快照保证一致）。"""

    acts: ActRepository
    act_records: ActRecordReader
    annotations: AnnotationReader
    branches: BranchRepository
    channels: ChannelRepository
    entities: EntityRepository
    events: EventRepository
    facts: FactRepository
    media_assets: MediaExportReader
    seats: SeatRepository
    sub_channels: SubChannelRepository
    terminations: TerminationRepository
    timelines: TimelineRepository
    worlds: WorldRepository
    timeline_service: TimelineService
    world_query_service: WorldQueryService

    async def _born_map(self, act_ids: Sequence[ActId]) -> dict[ActId, BornInfo]:
        ids = [a for a in dict.fromkeys(act_ids) if a]
        if not ids:
            return {}
        acts = list(await self.acts.by_ids(ids))
        names: dict[BranchId, str] = {}
        for bid in {a.branch_id for a in acts}:
            b = await self.branches.get(bid)
            if b is not None:
                names[bid] = b.name
        return {a.id: BornInfo(act_depth=a.depth, branch_name=names.get(a.branch_id)) for a in acts}

    async def load_assets(
        self,
        world_id: WorldId,
        include: IncludeMedia,
        *,
        act_ids: Sequence[ActId] = (),
        channel_id: ChannelId | None = None,
    ) -> list[ExportAssetView]:
        if include == "none":
            return []
        items = list(
            await self.media_assets.assets_for_export(
                world_id, act_ids=list(act_ids), channel_id=channel_id, include=include
            )
        )
        logger.debug("assets for export world=%s include=%s → %d", world_id, include, len(items))
        return items

    async def gather_module(self, world_id: WorldId, *, include_media: IncludeMedia = "all") -> ModuleInputs:
        w = await self.worlds.get(world_id)
        if w is None:
            raise NotFound("world", world_id)
        facts = await self.world_query_service.module_facts_query(world_id)
        entities = list(await self.entities.list(world_id, include_archived=True))
        born = await self._born_map([f.born_act_id for f in facts if f.born_act_id])
        assets = await self.load_assets(world_id, include_media)
        logger.debug(
            "module inputs gathered world=%s entities=%d facts=%d assets=%d",
            world_id,
            len(entities),
            len(facts),
            len(assets),
        )
        return ModuleInputs(world=w, entities=entities, facts=facts, born=born, assets=assets)

    async def gather_script(self, branch_id: BranchId, *, include_media: IncludeMedia = "all") -> ScriptInputs:
        branch = await self.timeline_service.get_branch(branch_id)
        ch = await self.channels.get(branch.channel_id)
        if ch is None:
            raise NotFound("channel", branch.channel_id)
        w = await self.worlds.get(ch.world_id)
        if w is None:
            raise NotFound("world", ch.world_id)
        lineage = [
            a
            for a in await self.timeline_service.branch_lineage(branch_id, committed_only=True)
            if a.status == "committed"
        ]
        lin_ids = [a.id for a in lineage]
        timeline = await self.timelines.get(ch.id)
        facts = list(await self.facts.by_world(w.id, layer="world")) + list(
            await self.facts.by_world(w.id, layer="channel", channel_id=ch.id)
        )
        terms = list(await self.terminations.for_facts([f.id for f in facts]))
        fol = facts_on_lineage(facts, terms, ch.id, lineage)
        records: dict[ActId, ActRecordView] = dict(await self.act_records.by_ids(lin_ids)) if lin_ids else {}
        annotations = list(await self.annotations.for_acts(ch.id, lin_ids)) if lin_ids else []
        inputs = ScriptInputs(
            world=w,
            entities=list(await self.entities.list(w.id, include_archived=True)),
            channel=ch,
            branch=branch,
            canon_branch_id=timeline.canon_branch_id if timeline else None,
            seats=list(await self.seats.by_channel(ch.id)),
            lineage=lineage,
            records=records,
            events=list(await self.events.by_acts(lin_ids)) if lin_ids else [],
            sub_channels=list(await self.sub_channels.by_acts(lin_ids)) if lin_ids else [],
            facts=fol,
            born=await self._born_map([x.fact.born_act_id for x in fol if x.fact.born_act_id]),
            annotations=annotations,
            assets=await self.load_assets(w.id, include_media, act_ids=lin_ids, channel_id=ch.id),
        )
        logger.debug(
            "script inputs gathered branch=%s acts=%d facts=%d events=%d annotations=%d",
            branch_id,
            len(lineage),
            len(fol),
            len(inputs.events),
            len(annotations),
        )
        return inputs
