"""RulebookImporter（11-import.md §4.4）+ Chunker（Q-013）。

``RulebookImportService.start_rulebook_import(…)``：类型与策略校验 → 建 job 与（新）世界 → 切块入库（parsing）。
不调模型、不开事务。
``RulebookImporter.step(job_id)``：只读取块与上下文（不开事务）→ **事务外**调用抽取（模型）→
``async with transaction():`` 短写事务落审阅项、标块、发进度。单块输出不合法 → 该块 failed 并继续；
提供方不可用 → job failed、cursor 保留，可 resume。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from dataclasses import dataclass, replace
from pathlib import PurePath
from typing import TYPE_CHECKING, ClassVar

from fireside_ioc import BaseService
from fireside_kernel.clock import Clock
from fireside_kernel.errors import DomainError, ErrorCode, ProviderError
from fireside_kernel.ids import ImportId, WorldId
from fireside_kernel.repositories import TransactionScope
from fireside_world.domain.model import Origin, ProfilePatch
from fireside_world.domain.ports import EntityRepository, WorldRepository

from fireside_import.application.common import NameIndex, make_item, resolve_by_name, structural_conflict
from fireside_import.config import ImportConfig
from fireside_import.domain.errors import invalid, policy, too_large
from fireside_import.domain.extraction import ExtractionContext, RulebookExtraction, SourceSpan
from fireside_import.domain.job import (
    Chunk,
    ImportItem,
    ImportJob,
    ImportMode,
    ItemConflict,
    ProposedEntity,
    ProposedFact,
    SourceKind,
    StructuredByName,
)
from fireside_import.domain.normalize import decode_text, entity_dedupe_key, fact_dedupe_key
from fireside_import.domain.ports import Extractor, FileStore, ImportRepository, PdfTextExtractor

if TYPE_CHECKING:
    from fireside_world.application.worlds import WorldService

    from fireside_import.application.common import ImportCommonService

logger = logging.getLogger(__name__)

TEXT_EXTS = frozenset({"md", "markdown", "txt", "json"})
_HEADING = re.compile(r"^(#{1,4})\s+(.+?)\s*#*\s*$")
# 纯文本章节标题（只在小说导入时识别）：「第一章 港口」「第十二回」「Chapter 3: Storm」「Part II」。
# 罗马数字写成严格形式，且其后不能紧跟字母，避免 "Part civil…" 里的 civil 被当成数字。
_CHAPTER_ZH = re.compile(r"^第[零〇一二三四五六七八九十百千万两0-9０-９]+[章节卷部回](?P<title>.*)$")
_CHAPTER_EN = re.compile(
    r"^(?:chapter|part|book)\s+(?:\d+|(?=[ivxlc])c{0,3}(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3}))(?![a-z0-9])(?P<title>.*)$",
    re.IGNORECASE,
)
_CHAPTER_MAX_CHARS = 60
# 标题里出现这些句读就是正文句子（「第三回合开始时，所有玩家……。」），不是章节标题。
_ZH_SENTENCE_MARKS = frozenset("，。！？；…")
_SENTENCE = re.compile(r"(?<=[。！？!?；;])|(?<=\.)\s")


# ====================================================================== Chunker
@dataclass(frozen=True, kw_only=True)
class ChunkSpec:
    index: int
    section_path: tuple[str, ...]
    body: str

    @property
    def text(self) -> str:
        head = " / ".join(self.section_path)
        return f"【{head}】\n{self.body}" if head else self.body

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


def _split_long(paragraph: str, limit: int) -> list[str]:
    sentences = [s for s in _SENTENCE.split(paragraph) if s]
    out: list[str] = []
    buf = ""
    for s in sentences:
        while len(s) > limit:  # 单句仍超长：硬切
            if buf:
                out.append(buf)
                buf = ""
            out.append(s[:limit])
            s = s[limit:]
        if len(buf) + len(s) > limit and buf:
            out.append(buf)
            buf = ""
        buf += s
    if buf:
        out.append(buf)
    return out


def _chapter_heading(line: str) -> str | None:
    """纯文本行是不是章节标题；是则返回标题。标题要短、不带句读，正文句子不会被吞成标题。"""
    text = line.strip()
    if not text or len(text) > _CHAPTER_MAX_CHARS:
        return None
    zh = _CHAPTER_ZH.match(text)
    if zh is not None:
        title = zh.group("title")
        return None if any(c in _ZH_SENTENCE_MARKS for c in title) or title.rstrip().endswith((".", "!", "?")) else text
    en = _CHAPTER_EN.match(text)
    if en is not None:
        title = en.group("title").rstrip()
        return None if title.endswith((".", "!", "?", ";")) or any(c in _ZH_SENTENCE_MARKS for c in title) else text
    return None


def _split_sections(text: str, *, chapters: bool = False) -> list[tuple[tuple[str, ...], list[str]]]:
    """按 #..#### 标题切节，记 section_path；空节丢弃。``chapters``：另认纯文本章节标题（小说导入）。"""
    sections: list[tuple[tuple[str, ...], list[str]]] = []
    path: list[tuple[int, str]] = []
    cur: list[str] = []
    cur_path: tuple[str, ...] = ()
    for line in text.replace("\r\n", "\n").split("\n"):
        m = _HEADING.match(line)
        chapter = _chapter_heading(line) if chapters and not m else None
        if chapter is not None:
            if any(x.strip() for x in cur):
                sections.append((cur_path, cur))
            path = [(1, chapter)]
            cur_path = (chapter,)
            cur = []
        elif m:
            if any(x.strip() for x in cur):
                sections.append((cur_path, cur))
            level = len(m.group(1))
            path = [p for p in path if p[0] < level] + [(level, m.group(2).strip())]
            cur_path = tuple(t for _, t in path)
            cur = []
        else:
            cur.append(line)
    if any(x.strip() for x in cur):
        sections.append((cur_path, cur))
    return sections


def _pack_body(body: str, limit: int) -> list[str]:
    """节正文 > limit → 按空行段落累加，单段 > limit → 按句切。"""
    if len(body) <= limit:
        return [body]
    paras = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    out: list[str] = []
    buf = ""
    for p in paras:
        pieces = [p] if len(p) <= limit else _split_long(p, limit)
        for piece in pieces:
            if buf and len(buf) + 2 + len(piece) > limit:
                out.append(buf)
                buf = ""
            buf = f"{buf}\n\n{piece}" if buf else piece
    if buf:
        out.append(buf)
    return out


def split_chunks(text: str, *, limit: int = 2000, chapters: bool = False) -> list[ChunkSpec]:
    """1) 按 #..#### 标题切节并记 section_path（``chapters`` 时另认「第一章」这类纯文本章节标题，只给小说用）；
    2) 节 > limit → 按空行段落累加，单段 > limit → 按句切；3) 块前缀 section_path（不计入 limit）。"""
    out: list[ChunkSpec] = []
    for sec_path, lines in _split_sections(text, chapters=chapters):
        for body in _pack_body("\n".join(lines).strip(), limit):
            out.append(ChunkSpec(index=len(out), section_path=sec_path, body=body))
    return out


# ====================================================================== start
def _ext(filename: str) -> str:
    return PurePath(filename).suffix.lower().lstrip(".")


def check_upload(filename: str, data: bytes, config: ImportConfig, *, allow_pdf: bool | None = None) -> str:
    """类型白名单与策略；``.pdf`` 且策略关 → E_IMPORT_POLICY（不建 job、不存文件）。返回扩展名。"""
    if len(data) > config.max_upload_mb * 1024 * 1024:
        raise too_large(config.max_upload_mb, len(data))
    ext = _ext(filename)
    pdf_ok = config.allow_pdf if allow_pdf is None else allow_pdf
    if ext == "pdf":
        if not pdf_ok:
            logger.info("pdf upload refused by policy file=%s", filename)
            raise policy(
                "当前设置不允许导入 PDF。请先转成文本或 Markdown，或在设置中开启 PDF 导入。",
                {"filename": filename, "policy": "allow_pdf"},
            )
        return ext
    if ext not in TEXT_EXTS:
        raise invalid("只支持 .md / .txt / .json 文件", {"filename": filename, "allowed": sorted(TEXT_EXTS)})
    return ext


class RulebookImportService(BaseService):
    """规则书导入的开始：校验、建 job 与世界、切块入库。"""

    clock: Clock
    imports: ImportRepository
    import_common_service: ImportCommonService
    world_service: WorldService

    async def start_rulebook_import(
        self,
        data: bytes,
        *,
        filename: str,
        config: ImportConfig | None = None,
        into_world_id: WorldId | None = None,
        name: str | None = None,
        pdf: PdfTextExtractor | None = None,
        files: FileStore | None = None,
        allow_pdf: bool | None = None,
        source_kind: SourceKind = "rulebook",
    ) -> ImportJob:
        config = config or ImportConfig()
        ext = check_upload(filename, data, config, allow_pdf=allow_pdf)
        pdf_allowed = config.allow_pdf if allow_pdf is None else allow_pdf
        if ext == "pdf":
            if pdf is None:
                raise invalid("PDF 导入需要安装 fireside[pdf-import]", {"filename": filename})
            text = await asyncio.to_thread(pdf.extract, data)
        else:
            text = await asyncio.to_thread(decode_text, data, filename=filename)
        if ext == "json":
            try:
                obj = json.loads(text)
            except json.JSONDecodeError:
                obj = None
            if isinstance(obj, dict) and "fireside_exchange" in obj:
                raise invalid("这是 Fireside 交换文档，请用模组加载入口", {"filename": filename})
        specs = await asyncio.to_thread(
            split_chunks, text, limit=config.chunk_max_chars, chapters=source_kind == "novel"
        )
        if not specs:
            raise invalid("文件里没有可以读取的文字", {"filename": filename})
        mode: ImportMode = "merge" if into_world_id else "new_world"
        mime = {"pdf": "application/pdf", "json": "application/json"}.get(
            ext, "text/markdown" if ext in ("md", "markdown") else "text/plain"
        )
        job = self.import_common_service.new_job(
            kind="rulebook",
            mode=mode,
            filename=filename,
            data=data,
            mime=mime,
            allow_pdf=pdf_allowed,
            title=name,
            source_kind=source_kind,
        )
        if into_world_id:
            await self.world_service.get_world(into_world_id)
            world_id = into_world_id
        else:
            w = await self.world_service.create_world(
                name=name or PurePath(filename).stem or "导入的世界", origin=Origin(kind="imported", source_ref=job.id)
            )
            world_id = w.id
        if files is not None:
            ref = await asyncio.to_thread(files.put, job.id, f"source.{ext}", data, mime)
            job = replace(job, source=replace(job.source, stored_ref=ref))
        job = replace(job, world_id=world_id, stats=replace(job.stats, chunks_total=len(specs))).to(
            "parsing", self.clock.now()
        )
        await self.imports.add_job(job)
        await self.imports.upsert_chunks(
            [
                Chunk(job_id=job.id, index=c.index, section_path=c.section_path, text=c.text, sha256=c.sha256)
                for c in specs
            ]
        )
        self.import_common_service.progress(job, "parsing")
        logger.info(
            "rulebook import started job=%s world=%s source=%s chunks=%d", job.id, world_id, source_kind, len(specs)
        )
        return job


# ====================================================================== step
def _target_world(job: ImportJob) -> WorldId:
    if job.world_id is None:
        raise invalid("这次导入没有目标世界", {"job_id": job.id})
    return job.world_id


def _excerpt(chunk: Chunk, span: SourceSpan | None) -> str:
    if span is not None and 0 <= span.start < span.end <= len(chunk.text):
        return chunk.text[span.start : span.end]
    return chunk.text[:200]


@dataclass(frozen=True, kw_only=True)
class _Prepared:
    job: ImportJob
    chunk: Chunk | None = None
    ctx: ExtractionContext | None = None


class RulebookImporter(BaseService):
    """规则书导入器（进程级单例）：逐块抽取并落审阅项。"""

    kind: ClassVar[str] = "rulebook"
    accepts: ClassVar[frozenset[str]] = TEXT_EXTS | {"pdf"}

    clock: Clock
    entities: EntityRepository
    imports: ImportRepository
    worlds: WorldRepository
    transaction: TransactionScope
    extractor: Extractor
    import_common_service: ImportCommonService

    # ---------------------------------------------------------------- 读
    async def _prepare(self, job_id: ImportId) -> _Prepared:
        """只读（不开事务）：取下一块与抽取上下文。"""
        job = await self.import_common_service.get_job(job_id)
        if job.status != "parsing":
            return _Prepared(job=job)
        chunk = await self.imports.next_pending_chunk(job_id)
        if chunk is None:
            return _Prepared(job=job)
        w = await self.worlds.get(job.world_id) if job.world_id else None
        if w is None or job.world_id is None:
            return _Prepared(job=job, chunk=chunk)
        known = [e.name for e in await self.entities.list(job.world_id)]
        known += [
            it.entity.name
            for it in await self.imports.list_items(job_id, kind="entity", limit=10_000)
            if it.entity and it.status in ("proposed", "accepted")
        ]
        ctx = ExtractionContext(
            source_kind=job.policy_snapshot.source_kind,
            world_name=w.name,
            known_entities=tuple(dict.fromkeys(known)),
            section_path=chunk.section_path,
            job_id=job_id,
            world_id=job.world_id,
        )
        return _Prepared(job=job, chunk=chunk, ctx=ctx)

    async def step(self, job_id: ImportId) -> bool:
        """处理一块；返回是否还有下一块。模型调用在任何写事务之外。"""
        prep = await self._prepare(job_id)
        job, chunk, ctx = prep.job, prep.chunk, prep.ctx
        if job.status != "parsing":
            logger.info("rulebook step skipped job=%s status=%s", job_id, job.status)
            return False
        if chunk is None:
            async with self.transaction():
                cur = await self.import_common_service.get_job(job_id)
                cur = cur.to("proposed", self.clock.now())
                await self.imports.update_job(cur)
                self.import_common_service.progress(cur, "proposed")
            logger.info(
                "rulebook parsing finished job=%s done=%d failed=%d",
                job_id,
                cur.stats.chunks_done,
                cur.stats.chunks_failed,
            )
            return False
        if ctx is None:
            async with self.transaction():
                await self.imports.update_job(
                    (await self.import_common_service.get_job(job_id)).failed(
                        self.clock.now(), ErrorCode.E_NOT_FOUND.value, "目标世界已不存在", chunk.index
                    )
                )
            logger.warning("rulebook job=%s target world gone; job failed", job_id)
            return False
        logger.debug("rulebook extract job=%s chunk=%d chars=%d", job_id, chunk.index, len(chunk.text))
        try:
            out = await self.extractor.extract_rulebook(chunk.text, ctx)  # 模型调用：不在任何写事务内
        except ProviderError as exc:
            if exc.code == ErrorCode.E_MODEL_OUTPUT_INVALID:
                return await self._chunk_failed(job_id, chunk, exc.message)
            async with self.transaction():
                cur = (await self.import_common_service.get_job(job_id)).with_stats(self.clock.now(), extract_calls=1)
                await self.imports.update_job(cur.failed(self.clock.now(), exc.code.value, exc.message, chunk.index))
            logger.warning(
                "rulebook job=%s provider failure at chunk=%d (%s); cursor kept", job_id, chunk.index, exc.code
            )
            return False
        except (DomainError, ValueError) as exc:
            return await self._chunk_failed(job_id, chunk, str(exc))
        async with self.transaction():
            await self._write(job_id, chunk, out)
        return True

    async def _chunk_failed(self, job_id: ImportId, chunk: Chunk, error: str) -> bool:
        async with self.transaction():
            await self.imports.mark_chunk(job_id, chunk.index, "failed", error[:500])
            cur = (await self.import_common_service.get_job(job_id)).with_stats(
                self.clock.now(), chunks_failed=1, extract_calls=1
            )
            cur = replace(cur, cursor=replace(cur.cursor, next_chunk_index=chunk.index + 1))
            await self.imports.update_job(cur)
            self.import_common_service.progress(cur, "parsing")
        logger.warning("rulebook chunk failed job=%s chunk=%d: %s", job_id, chunk.index, error[:200])
        return True

    # ---------------------------------------------------------------- 写
    async def _write(self, job_id: ImportId, chunk: Chunk, out: RulebookExtraction) -> None:
        job = await self.import_common_service.get_job(job_id)
        now = self.clock.now()
        world_id = _target_world(job)
        names = NameIndex(await self.entities.list(world_id))
        for it in await self.imports.list_items(job_id, kind="entity", limit=10_000):
            if it.entity and it.status in ("proposed", "accepted"):
                names.add(it.id, it.entity.kind, it.entity.name, it.entity.aliases)
        world_facts = await self.import_common_service.effective_world_facts(world_id)
        items: list[ImportItem] = []
        seen_keys: set[str] = set()
        for e in out.entities:
            key = entity_dedupe_key(e.kind, e.name)
            if names.match(e.kind, e.name, e.aliases) or key in seen_keys:
                logger.debug("entity %r already known; skipped", e.name)
                continue
            seen_keys.add(key)
            p = ProposedEntity(
                kind=e.kind,
                name=e.name,
                aliases=tuple(e.aliases),
                summary=e.summary,
                attributes=dict(e.attributes),
                profile=ProfilePatch(
                    persona=e.profile.persona,
                    voice=e.profile.voice,
                    motivation=e.profile.motivation,
                    initial_beliefs=tuple(e.profile.initial_beliefs),
                    play_notes=e.profile.play_notes,
                )
                if e.profile
                else None,
            )
            items.append(
                make_item(job, now, entity=p, chunk_index=chunk.index, source_excerpt=_excerpt(chunk, e.source_span))
            )
        new_names = NameIndex(await self.entities.list(world_id))  # 仅已落库实体用于冲突判断
        for f in out.facts:
            sb = None
            if f.structured is not None:
                sb = StructuredByName(
                    subject_name=f.structured.subject_name,
                    predicate=f.structured.predicate,
                    object_name=f.structured.object_name,
                    literal=f.structured.literal,
                    qualifier=f.structured.qualifier,
                )
            p = ProposedFact(
                statement=f.statement,
                structured_by_name=sb,
                scope="common",
                presentation=f.presentation,
                tags=tuple(f.tags),
                layer="world",
            )
            key = fact_dedupe_key(f.statement)
            excerpt = _excerpt(chunk, f.source_span)
            if (
                key in seen_keys
                or await self.import_common_service.duplicate_of(world_id, p) is not None
                or await self.imports.items_by_dedupe(job_id, key)
            ):
                items.append(
                    make_item(
                        job,
                        now,
                        fact=p,
                        status="rejected",
                        reason="duplicate",
                        chunk_index=chunk.index,
                        source_excerpt=excerpt,
                    )
                )
                seen_keys.add(key)
                continue
            seen_keys.add(key)
            clash = structural_conflict(world_facts, resolve_by_name(p, new_names))
            if clash is not None:
                items.append(
                    make_item(
                        job,
                        now,
                        fact=p,
                        status="conflicted",
                        conflict=ItemConflict(existing_fact_id=clash.id),
                        chunk_index=chunk.index,
                        source_excerpt=excerpt,
                    )
                )
                continue
            items.append(make_item(job, now, fact=p, chunk_index=chunk.index, source_excerpt=excerpt))
        await self.imports.add_items(items)
        await self.imports.mark_chunk(job_id, chunk.index, "done")
        st = {"proposed": 0, "rejected": 0, "conflicted": 0}
        for it in items:
            st[it.status] = st.get(it.status, 0) + 1
        cur = job.with_stats(
            now,
            chunks_done=1,
            extract_calls=1,
            items_proposed=st["proposed"],
            items_rejected=st["rejected"],
            items_conflicted=st["conflicted"],
        )
        cur = replace(cur, cursor=replace(cur.cursor, next_chunk_index=chunk.index + 1))
        await self.imports.update_job(cur)
        self.import_common_service.progress(cur, "parsing")
        logger.info(
            "rulebook chunk done job=%s chunk=%d entities=%d facts=%d items=%s",
            job_id,
            chunk.index,
            len(out.entities),
            len(out.facts),
            st,
        )
