"""固定作品取用：交换快照重建独立世界与幕树，全部本地操作。"""

from __future__ import annotations

import asyncio
import copy
import io
import json
import zipfile
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from fireside_channel.application import SeatSpec
from fireside_channel.domain.model import Author, Content, Event, Occupant, SubChannel
from fireside_channel.domain.permissions.matrix import PermissionMatrix
from fireside_curation.domain.annotation import AnnotationRefs
from fireside_export.domain.ports import ExchangeDocument
from fireside_export.domain.publication import WorkUse, WorkVersion
from fireside_import.application.common import remap_triple
from fireside_import.application.module_loader import ParsedUpload, _parse
from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import ValidationError
from fireside_kernel.ids import ActId, EntityId, EventId, FactId, SubChannelId, new_event_id, new_sub_channel_id
from fireside_rehearsal.domain.model import Achievement, ActRecord, Deviation, Direction, Summary
from fireside_store import SqlRepositories
from fireside_timeline.domain.model import Scene
from fireside_world.domain.model import FactDraft, Knowledge, Provenance
from pydantic import TypeAdapter

if TYPE_CHECKING:
    from fireside_curation.application import AnnotationService
    from fireside_import.application import ModuleLoaderService
    from fireside_media.application import MediaRestoreService
    from fireside_rehearsal.application import RepoEntityProbe
    from fireside_timeline.application import TimelineService
    from fireside_world.application import FactService

    from fireside_server.composition import CompositionService


def _module_bundle(parsed: ParsedUpload) -> bytes:
    doc = copy.deepcopy(parsed.doc)
    doc["kind"] = "module"
    doc["facts"] = [fact for fact in doc.get("facts", ()) if fact["layer"] == "world"]
    for fact in doc["facts"]:
        fact.pop("terminated_at_depth", None)
    for key in ("channel", "branch", "seats", "acts", "annotations"):
        doc.pop(key, None)
    for asset in doc.get("assets", ()):
        bindings: list[dict[str, Any]] = []
        asset["bindings"] = bindings  # 完整 id 映射建立后一次性还原全部绑定。
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("document.json", json.dumps(doc, ensure_ascii=False))
        for name, data in parsed.blobs.items():
            archive.writestr(name, data)
    return buffer.getvalue()


class SnapshotWorkInstaller(BaseService):
    repos: SqlRepositories
    clock: Clock
    module_loader_service: ModuleLoaderService
    media_restore_service: MediaRestoreService
    composition_service: CompositionService
    timeline_service: TimelineService
    fact_service: FactService
    entity_probe: RepoEntityProbe
    annotation_service: AnnotationService

    async def _restore_annotations(self, document: ExchangeDocument, remap: dict[str, str]) -> None:
        # 交换文档是开放 JSON；类型由 schema 在发布和读取 bundle 时校验。
        for source in document.get("annotations", ()):
            refs = source.get("refs") or {}
            annotation = await self.annotation_service.create_annotation(
                ActId(remap[source["act_id"]]),
                kind=source["kind"],
                text=source["text"],
                refs=AnnotationRefs(
                    event_ids=tuple(EventId(remap[ref]) for ref in refs.get("event_ids", ()) if ref in remap),
                    fact_ids=tuple(FactId(remap[ref]) for ref in refs.get("fact_ids", ()) if ref in remap),
                ),
            )
            remap[source["id"]] = annotation.id
            if source.get("status") == "resolved":
                resolved_act_id = remap.get(source.get("resolved_act_id"))
                await self.annotation_service.update_annotation(
                    annotation.id,
                    status="resolved",
                    resolved_act_id=ActId(resolved_act_id) if resolved_act_id else None,
                )

    async def install(self, version: WorkVersion, bundle: bytes, *, title: str | None = None) -> WorkUse:  # noqa: C901 - 固定快照在同一个事务内重建
        parsed = await asyncio.to_thread(_parse, bundle, "bundle.zip")
        document = parsed.doc
        loaded = await self.module_loader_service.load_module(
            await asyncio.to_thread(_module_bundle, parsed),
            filename="publication.zip",
            restorer=self.media_restore_service.restore_imported_asset,
        )
        remap: dict[str, str] = {document["world"]["id"]: loaded.world_id}
        cursor = None
        while items := await self.repos.imports.list_items(loaded.job.id, limit=100, after_id=cursor):
            for item in items:
                source = item.entity.source_id if item.entity else item.fact.source_id if item.fact else None
                if source and item.created_ref:
                    remap[source] = item.created_ref
            cursor = items[-1].id
        source_seats = document.get("seats", ())
        actors = [EntityId(remap[seat["entity_id"]]) for seat in source_seats if seat.get("entity_id") in remap]
        if document["kind"] == "module":
            actors = [
                entity.id for entity in await self.repos.entities.list(loaded.world_id) if entity.kind == "character"
            ]
        source_channel = document.get("channel", {})
        chosen_title = title.strip() if title is not None else source_channel.get("title") or document["world"]["name"]
        if not chosen_title:
            raise ValidationError("剧本需要一个标题")
        matrix = (
            TypeAdapter(PermissionMatrix).validate_python(source_channel["permissions"])
            if source_channel.get("permissions")
            else None
        )
        channel = await self.composition_service.create_channel_with_timeline(
            world_id=loaded.world_id,
            title=chosen_title,
            preset="screenwriter",
            matrix=matrix,
            seats=[SeatSpec(entity_id=entity_id, occupant=Occupant(kind="agent")) for entity_id in actors],
            settings=None,
            owner_principal_id=None,
        )
        if source_channel.get("id"):
            remap[source_channel["id"]] = channel.id
        timeline = await self.timeline_service.get_timeline(channel.id)
        if timeline.canon_branch_id is None:
            raise ValidationError("新剧本缺少版本线")
        branch_id = timeline.canon_branch_id
        seats = await self.repos.seats.by_channel(channel.id)
        by_entity = {seat.entity_id: seat.id for seat in seats if seat.entity_id is not None}
        driver = next(seat.id for seat in seats if seat.role == "driver")
        seat_map = {
            seat["id"]: by_entity[EntityId(remap[seat["entity_id"]])] if seat.get("entity_id") in remap else driver
            for seat in source_seats
        }
        # 幕的事实与事件只从固定快照重建；不读取源世界，也不调用 Agent。
        for source_act in document.get("acts", ()):
            scene = source_act.get("scene")
            act = await self.timeline_service.open_draft(
                branch_id,
                title=source_act.get("title"),
                scene=Scene(
                    time=scene.get("time"),
                    place=remap.get(scene.get("place"), scene.get("place")),
                    setting=scene.get("setting"),
                )
                if scene
                else None,
                reason="import",
            )
            remap[source_act["id"]] = act.id
            event_map = {}
            sub_map: dict[str, SubChannelId] = {}
            for item in source_act.get("events", ()):
                audience = tuple(
                    dict.fromkeys(
                        [
                            driver,
                            *[
                                by_entity[EntityId(remap[eid])]
                                for eid in item.get("audience", ())
                                if eid in remap and EntityId(remap[eid]) in by_entity
                            ],
                        ]
                    )
                )
                sub_id = None
                if item.get("scope") != "main":
                    key = item.get("sub_channel_id") or item["scope"]
                    if key not in sub_map:
                        sub_id = new_sub_channel_id()
                        sub_map[key] = sub_id
                        await self.repos.sub_channels.add(
                            SubChannel(
                                id=sub_id,
                                channel_id=channel.id,
                                act_id=act.id,
                                kind=item["scope"],
                                member_seat_ids=tuple(seat for seat in audience if seat != driver),
                                status="closed",
                                created_at=self.clock.now(),
                                closed_at=self.clock.now(),
                            )
                        )
                    sub_id = sub_map[key]
                source_author = item["author"]
                author_entity = remap.get(source_author.get("entity_id"))
                author = (
                    Author.seat(by_entity[EntityId(author_entity)])
                    if source_author["kind"] == "seat" and author_entity
                    else Author(kind=source_author["kind"])
                )
                if item["kind"] == "inner_monologue":
                    audience = (author.seat_id,) if author.seat_id is not None else ()
                event_id = new_event_id()
                event_map[item["id"]] = event_id
                remap[item["id"]] = event_id
                await self.repos.events.add(
                    Event(
                        id=event_id,
                        channel_id=channel.id,
                        sub_channel_id=sub_id,
                        act_id=act.id,
                        seq=item["seq"],
                        kind=item["kind"],
                        author=author,
                        content=Content(text=item["text"], structured=remap_triple(item.get("structured"), remap)),
                        audience_seat_ids=audience,
                        created_at=self.clock.now(),
                    )
                )
            direction = source_act.get("direction")
            summary = source_act.get("summary") or {}
            await self.repos.act_records.save(
                ActRecord(
                    act_id=act.id,
                    direction=Direction(text=direction["text"], granularity=direction["granularity"])
                    if direction
                    else None,
                    present_seat_ids=tuple(seat_map[seat] for seat in source_act.get("cast", ()) if seat in seat_map),
                    summary=Summary(
                        achievement=tuple(
                            Achievement(
                                goal=item["goal"],
                                status=item["status"],
                                evidence_event_ids=tuple(
                                    event_map[e] for e in item.get("evidence_event_ids", ()) if e in event_map
                                ),
                            )
                            for item in summary.get("achievement", ())
                        ),
                        deviations=tuple(
                            Deviation(
                                kind=item["kind"],
                                text=item["text"],
                                disposition=item.get("disposition"),
                                evidence_event_ids=tuple(
                                    event_map[e] for e in item.get("evidence_event_ids", ()) if e in event_map
                                ),
                            )
                            for item in summary.get("deviations", ())
                        ),
                    ),
                )
            )
            for fact in document.get("facts", ()):
                born = fact.get("provenance", {}).get("born") or {}
                if fact["layer"] == "channel" and born.get("act_depth") == source_act["depth"]:
                    knowledge = fact["knowledge"]
                    local = await self.fact_service.create_fact(
                        FactDraft(
                            world_id=loaded.world_id,
                            layer="channel",
                            channel_id=channel.id,
                            born_act_id=act.id,
                            statement=fact["statement"],
                            structured=remap_triple(fact.get("structured"), remap),
                            knowledge=Knowledge(
                                scope=knowledge["scope"],
                                known_by=tuple(EntityId(remap[e]) for e in knowledge.get("known_by", ()) if e in remap),
                            ),
                            presentation=fact.get("presentation"),
                            tags=tuple(fact.get("tags", ())),
                            provenance=Provenance(
                                kind="import",
                                author_role="importer",
                                import_job_id=loaded.job.id,
                                import_source_id=fact["id"],
                            ),
                        )
                    )
                    remap[fact["id"]] = local.id
                if fact.get("terminated_at_depth") == source_act["depth"] and fact["id"] in remap:
                    await self.fact_service.terminate_fact(FactId(remap[fact["id"]]), act_id=act.id, cause="event")
            await self.timeline_service.commit_apply(act.id)
        await self._restore_annotations(document, remap)
        for asset in document.get("assets", ()):
            restored = await self.media_restore_service.restore_imported_asset(
                loaded.world_id,
                asset,
                parsed.blobs.get(asset.get("filename")),
                import_job_id=loaded.job.id,
                id_remap=remap,
            )
            if restored:
                remap[asset["id"]] = restored
        for entity in document.get("entities", ()):
            avatar = remap.get(entity.get("avatar"))
            if avatar and entity["id"] in remap:
                local_entity = await self.repos.entities.get(EntityId(remap[entity["id"]]))
                if local_entity:
                    await self.repos.entities.save(replace(local_entity, avatar_ref=avatar))
        draft = await self.timeline_service.open_draft(branch_id, reason="import")
        await self.repos.act_records.save(
            ActRecord(act_id=draft.id, direction=Direction(text=""), present_seat_ids=tuple(by_entity.values()))
        )
        return WorkUse(
            world_id=loaded.world_id,
            channel_id=channel.id,
            branch_id=branch_id,
            act_id=draft.id,
            source_version_id=version.id,
        )
