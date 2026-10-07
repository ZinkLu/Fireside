"""ScriptImporter（P2，11-import.md §4.6）：剧本 / 模组文本 → 新 channel 的幕、事件与受众 + 待审的设定 / 信念。

- ``prepare(data, …)``：按规则切场（标题 / 第 N 场 / INT. EXT. / 内景 外景），切不出来再用模型兜底
  （事务外）；随后一个短写事务建世界（可选）、channel（编剧写法）、时间线与 job，场次存为块。
- ``step(job_id)``：只读取块 → **事务外**抽取一场 → 短写事务：补人物与席位、开草稿幕、写幕内容
  （``ActRecordWriter``）、写事件（密谈进私下场次并留降级摘要）、声称 → believes 待审项、叙述确立 → 待审项、定稿。
- 全部场次完成后给出自检 ``self_check.unexplained``（信息流向无法解释处），不阻塞导入。
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from dataclasses import dataclass, replace
from pathlib import PurePath
from typing import TYPE_CHECKING, ClassVar

from fireside_channel.application.channels import SeatSpec
from fireside_channel.domain.model import Author, Content
from fireside_channel.domain.ports import ActCastProvider, EntityProbe, SeatRepository
from fireside_channel.domain.rules import ACTION_PHRASES
from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import DomainError, ErrorCode, ProviderError
from fireside_kernel.ids import ChannelId, EntityId, ImportId, SeatId, WorldId
from fireside_kernel.repositories import TransactionScope
from fireside_kernel.text import normalize_statement
from fireside_timeline.domain.model import Scene
from fireside_world.domain.model import Origin
from fireside_world.domain.ports import EntityRepository

from fireside_import.application.common import NameIndex, make_item
from fireside_import.config import ImportConfig
from fireside_import.domain.errors import invalid, too_large
from fireside_import.domain.extraction import ExtractionContext, SceneExtraction
from fireside_import.domain.job import Chunk, ImportItem, ImportJob, ProposedFact, SelfCheck, StructuredByName
from fireside_import.domain.normalize import decode_text
from fireside_import.domain.ports import ActRecordWriter, Extractor, ImportRepository

if TYPE_CHECKING:
    from fireside_channel.application.channels import ChannelService
    from fireside_channel.application.events import ChannelEventService
    from fireside_timeline.application.service import TimelineService
    from fireside_world.application.entities import EntityService
    from fireside_world.application.worlds import WorldService

    from fireside_import.application.common import ImportCommonService

logger = logging.getLogger(__name__)

_SCENE_HEAD = re.compile(
    r"^\s*(?:#{1,3}\s+.+|第[一二三四五六七八九十百零〇\d]+[场幕景].*|(?:INT|EXT|INT\./EXT)\.\s*.+|[内外]景[\s：:].*)\s*$",
    re.IGNORECASE,
)


@dataclass(frozen=True, kw_only=True)
class ScenePiece:
    title: str
    text: str


def split_scenes_by_rules(text: str) -> list[ScenePiece]:
    lines = text.replace("\r\n", "\n").split("\n")
    out: list[ScenePiece] = []
    title: str | None = None
    buf: list[str] = []
    for line in lines:
        if _SCENE_HEAD.match(line):
            if title is not None or any(x.strip() for x in buf):
                body = "\n".join(buf).strip()
                if body:
                    out.append(ScenePiece(title=title or "", text=body))
            title = line.strip().lstrip("#").strip()
            buf = []
        else:
            buf.append(line)
    body = "\n".join(buf).strip()
    if body:
        out.append(ScenePiece(title=title or "", text=body))
    return out


class ScriptImporter(BaseService):
    """剧本导入器（进程级单例）：切场、逐场抽取并写幕、事件与待审项。"""

    kind: ClassVar[str] = "script"
    accepts: ClassVar[frozenset[str]] = frozenset({"md", "markdown", "txt"})

    clock: Clock
    entities: EntityRepository
    imports: ImportRepository
    seats: SeatRepository
    transaction: TransactionScope
    extractor: Extractor
    record_writer: ActRecordWriter
    cast_provider: ActCastProvider
    probe: EntityProbe
    import_common_service: ImportCommonService
    world_service: WorldService
    entity_service: EntityService
    channel_service: ChannelService
    channel_event_service: ChannelEventService
    timeline_service: TimelineService

    # ---------------------------------------------------------------- prepare
    async def prepare(
        self,
        data: bytes,
        *,
        filename: str,
        title: str | None = None,
        world_id: WorldId | None = None,
        config: ImportConfig | None = None,
    ) -> ImportJob:
        config = config or ImportConfig()
        if len(data) > config.max_upload_mb * 1024 * 1024:
            raise too_large(config.max_upload_mb, len(data))
        ext = PurePath(filename).suffix.lower().lstrip(".")
        if ext not in self.accepts:
            raise invalid("剧本导入只支持 .md / .txt 文件", {"filename": filename})
        text = await asyncio.to_thread(decode_text, data, filename=filename)
        pieces = await asyncio.to_thread(split_scenes_by_rules, text)
        logger.info("script import prepare file=%s chars=%d rule_scenes=%d", filename, len(text), len(pieces))
        if len(pieces) <= 1 and len(text) > 0:
            try:  # 模型兜底（事务外）
                spans = list(await self.extractor.split_scenes(text))
                model_pieces = [
                    ScenePiece(title=s.title, text=text[s.start : s.end].strip())
                    for s in spans
                    if 0 <= s.start < s.end <= len(text) and text[s.start : s.end].strip()
                ]
                if len(model_pieces) > len(pieces):
                    pieces = model_pieces
                    logger.info("script scenes split by model n=%d", len(pieces))
            except (DomainError, ValueError):
                logger.warning("model scene split failed; using rule-based split", exc_info=True)
        if not pieces:
            raise invalid("文件里没有可以读取的场次", {"filename": filename})
        async with self.transaction():
            job = self.import_common_service.new_job(
                kind="script", mode="new_channel", filename=filename, data=data, mime="text/plain", title=title
            )
            if world_id:
                await self.world_service.get_world(world_id)
            else:
                world_id = (
                    await self.world_service.create_world(
                        name=title or PurePath(filename).stem or "导入的剧本",
                        origin=Origin(kind="imported", source_ref=job.id),
                    )
                ).id
            c = await self.channel_service.create_channel(
                self.probe,
                world_id=world_id,
                title=title or PurePath(filename).stem or "导入的剧本",
                preset="screenwriter",
            )
            t = await self.timeline_service.ensure_timeline(c.id)
            job = replace(
                job,
                world_id=world_id,
                channel_id=c.id,
                branch_id=t.canon_branch_id,
                stats=replace(job.stats, chunks_total=len(pieces)),
                self_check=SelfCheck(),
            )
            job = job.to("parsing", self.clock.now())
            await self.imports.add_job(job)
            await self.imports.upsert_chunks(
                [
                    Chunk(
                        job_id=job.id,
                        index=i,
                        section_path=(p.title,) if p.title else (),
                        text=p.text,
                        sha256=hashlib.sha256(p.text.encode("utf-8")).hexdigest(),
                    )
                    for i, p in enumerate(pieces)
                ]
            )
            self.import_common_service.progress(job, "parsing")
        logger.info(
            "script import prepared job=%s world=%s channel=%s scenes=%d", job.id, world_id, job.channel_id, len(pieces)
        )
        return job

    # ---------------------------------------------------------------- step
    async def step(self, job_id: ImportId) -> bool:
        job = await self.import_common_service.get_job(job_id)
        if job.status != "parsing":
            return False
        chunk = await self.imports.next_pending_chunk(job_id)
        known = tuple(e.name for e in await self.entities.list(job.world_id)) if chunk and job.world_id else ()
        if chunk is None:
            async with self.transaction():
                cur = (await self.import_common_service.get_job(job_id)).to("proposed", self.clock.now())
                await self.imports.update_job(cur)
                self.import_common_service.progress(cur, "proposed")
            logger.info(
                "script import finished job=%s unexplained=%d",
                job_id,
                len(cur.self_check.unexplained) if cur.self_check else 0,
            )
            return False
        ctx = ExtractionContext(
            known_entities=known, section_path=chunk.section_path, job_id=job_id, world_id=job.world_id
        )
        logger.debug("script extract job=%s scene=%d chars=%d", job_id, chunk.index, len(chunk.text))
        try:
            x = await self.extractor.extract_scene(chunk.text, ctx)  # 模型调用：不在写事务内
        except ProviderError as exc:
            if exc.code != ErrorCode.E_MODEL_OUTPUT_INVALID:
                async with self.transaction():
                    await self.imports.update_job(
                        (await self.import_common_service.get_job(job_id)).failed(
                            self.clock.now(), exc.code.value, exc.message, chunk.index
                        )
                    )
                logger.warning("script job=%s provider failure at scene=%d (%s)", job_id, chunk.index, exc.code)
                return False
            return await self._chunk_failed(job_id, chunk, exc.message)
        except (DomainError, ValueError) as exc:
            return await self._chunk_failed(job_id, chunk, str(exc))
        async with self.transaction():
            await self._write(job_id, chunk, x)
        return True

    async def _chunk_failed(self, job_id: ImportId, chunk: Chunk, error: str) -> bool:
        async with self.transaction():
            await self.imports.mark_chunk(job_id, chunk.index, "failed", error[:500])
            cur = (await self.import_common_service.get_job(job_id)).with_stats(
                self.clock.now(), chunks_failed=1, extract_calls=1
            )
            await self.imports.update_job(cur)
            self.import_common_service.progress(cur, "parsing")
        logger.warning("script scene failed job=%s scene=%d: %s", job_id, chunk.index, error[:200])
        return True

    # ---------------------------------------------------------------- write
    async def _ensure_seat(self, job: ImportJob, names: NameIndex, seats: dict[EntityId, SeatId], name: str) -> SeatId:
        world_id, channel_id = _job_targets(job)
        resolved = names.resolve(name)
        eid = EntityId(resolved) if resolved is not None else None
        if eid is None or names.kind_of.get(eid) != "character":
            e = await self.entity_service.create_entity(world_id, kind="character", name=name)
            names.add(e.id, e.kind, e.name, e.aliases)
            eid = e.id
            logger.info("script import created character %r id=%s", name, eid)
        if eid not in seats:
            s = await self.channel_service.add_seat(self.probe, channel_id, SeatSpec(entity_id=eid))
            seats[eid] = s.id
        return seats[eid]

    async def _write(self, job_id: ImportId, chunk: Chunk, x: SceneExtraction) -> None:
        job = await self.import_common_service.get_job(job_id)
        world_id, channel_id = _job_targets(job)
        if job.branch_id is None:
            raise invalid("这次导入没有目标线", {"job_id": job_id})
        now = self.clock.now()
        names = NameIndex(await self.entities.list(world_id))
        seats = {s.entity_id: s.id for s in await self.seats.by_channel(channel_id) if s.entity_id}
        present_names = list(
            dict.fromkeys([*x.present, *(ln.speaker for ln in x.lines if ln.speaker and ln.kind != "narration")])
        )
        present = [await self._ensure_seat(job, names, seats, n) for n in present_names]
        title = x.title or (chunk.section_path[0] if chunk.section_path else f"第{chunk.index + 1}场")
        act = await self.timeline_service.open_draft(
            job.branch_id, title=title, scene=Scene(time=x.time, place=x.place), reason="rehearsal"
        )
        await self.record_writer.write(act.id, direction_text=title, present_seat_ids=present)
        cp = self.cast_provider
        sub_id = None
        private = x.is_private and len(present) >= 2
        if private:
            sub_id = (
                await self.channel_event_service.open_sub_channel(
                    cp, channel_id=channel_id, act_id=act.id, kind="private", member_seat_ids=present
                )
            ).id
        for ln in x.lines:
            if ln.kind == "narration" or not ln.speaker:
                author = Author.driver()
                kind = "narration"
            else:
                author = Author.seat(await self._ensure_seat(job, names, seats, ln.speaker))
                kind = ln.kind
            await self.channel_event_service.append_event(
                cp,
                channel_id=channel_id,
                act_id=act.id,
                kind=kind,
                author=author,
                content=Content(text=ln.text),
                sub_channel_id=sub_id,
            )
        if sub_id:
            await self.channel_event_service.close_sub_channel(cp, self.probe, sub_id, action_phrase=ACTION_PHRASES[0])
        items: list[ImportItem] = []
        for c in x.claims:
            p = ProposedFact(
                statement=f"{c.speaker}以为{c.statement}",
                scope="secret",
                known_by_names=(c.speaker,),
                structured_by_name=StructuredByName(subject_name=c.speaker, predicate="believes", literal=c.statement),
                layer="channel",
                channel_id=channel_id,
                born_act_id=act.id,
                tags=("信念",),
            )
            items.append(make_item(job, now, fact=p, chunk_index=chunk.index, source_excerpt=c.statement))
        for n in x.narrated_facts:
            sb = None
            if n.structured:
                sb = StructuredByName(
                    subject_name=n.structured.subject_name,
                    predicate=n.structured.predicate,
                    object_name=n.structured.object_name,
                    literal=n.structured.literal,
                    qualifier=n.structured.qualifier,
                )
            p = ProposedFact(
                statement=n.statement,
                structured_by_name=sb,
                layer="channel",
                channel_id=channel_id,
                born_act_id=act.id,
            )
            items.append(make_item(job, now, fact=p, chunk_index=chunk.index, source_excerpt=n.statement))
        await self.imports.add_items(items)
        await self.timeline_service.commit_check(act.id)
        await self.timeline_service.commit_apply(act.id)
        sc = _self_check(job.self_check or SelfCheck(), x, audience=present_names, scene_no=chunk.index + 1)
        await self.imports.mark_chunk(job_id, chunk.index, "done")
        cur = replace(job, self_check=sc).with_stats(now, chunks_done=1, extract_calls=1, items_proposed=len(items))
        cur = replace(cur, cursor=replace(cur.cursor, next_chunk_index=chunk.index + 1))
        await self.imports.update_job(cur)
        self.import_common_service.progress(cur, "parsing")
        logger.info(
            "script scene done job=%s scene=%d act=%s private=%s lines=%d items=%d",
            job_id,
            chunk.index,
            act.id,
            private,
            len(x.lines),
            len(items),
        )


def _job_targets(job: ImportJob) -> tuple[WorldId, ChannelId]:
    if job.world_id is None or job.channel_id is None:
        raise invalid("这次导入没有目标世界或剧本", {"job_id": job.id})
    return job.world_id, job.channel_id


def _self_check(sc: SelfCheck, x: SceneExtraction, *, audience: list[str], scene_no: int) -> SelfCheck:
    """接收者"此前已在受众中却当新信息"或"此前从未在受众中却表现为已知" → unexplained。"""
    known = {k: set(v) for k, v in sc.known.items()}
    unexplained = list(sc.unexplained)
    for r in x.reveals:
        key = normalize_statement(r.info)
        before = known.get(key, set())
        for name in r.to:
            if r.as_new and name in before:
                unexplained.append(f"第{scene_no}场「{r.info}」：{name}此前已经在场得知，却被当作新消息")
            elif not r.as_new and name not in before:
                unexplained.append(f"第{scene_no}场「{r.info}」：{name}此前从未在场得知，却表现为已经知道")
    for info in [r.info for r in x.reveals] + [c.statement for c in x.claims]:
        known.setdefault(normalize_statement(info), set()).update(audience)
    return SelfCheck(unexplained=tuple(unexplained), known={k: tuple(sorted(v)) for k, v in known.items()})
