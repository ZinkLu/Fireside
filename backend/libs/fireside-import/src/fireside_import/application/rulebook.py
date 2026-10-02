"""RulebookImporter（11-import.md §4.4）+ Chunker（Q-013）。

``start_rulebook_import(uow, …)``：类型与策略校验 → 建 job 与（新）世界 → 切块入库（parsing）。不调模型。
``RulebookImporter.step(uow_factory, job_id)``：只读 uow 取块与上下文 → **事务外**调用抽取（模型）→ 新开短写 uow
落审阅项、标块、发进度。单块输出不合法 → 该块 failed 并继续；提供方不可用 → job failed、cursor 保留，可 resume。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import PurePath
from typing import Any

from fireside_kernel.errors import DomainError, ErrorCode, ProviderError
from fireside_world.application import worlds as world_app
from fireside_world.domain.model import Origin

from fireside_import.application.common import (
    NameIndex,
    duplicate_of,
    effective_world_facts,
    get_job,
    make_item,
    new_job,
    progress,
    resolve_by_name,
    structural_conflict,
)
from fireside_import.config import ImportConfig
from fireside_import.domain.errors import invalid, policy, too_large
from fireside_import.domain.extraction import ExtractionContext, RulebookExtraction
from fireside_import.domain.job import (
    Chunk,
    ImportItem,
    ImportJob,
    ItemConflict,
    ProposedEntity,
    ProposedFact,
    StructuredByName,
)
from fireside_import.domain.normalize import decode_text, entity_dedupe_key, fact_dedupe_key
from fireside_import.domain.ports import Extractor, FileStore, PdfTextExtractor

logger = logging.getLogger(__name__)

TEXT_EXTS = frozenset({"md", "markdown", "txt", "json"})
_HEADING = re.compile(r"^(#{1,4})\s+(.+?)\s*#*\s*$")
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


def split_chunks(text: str, *, limit: int = 2000) -> list[ChunkSpec]:
    """1) 按 #..#### 标题切节并记 section_path；2) 节 > limit → 按空行段落累加，单段 > limit → 按句切；
    3) 块前缀 section_path（不计入 limit）。"""
    sections: list[tuple[tuple[str, ...], list[str]]] = []
    path: list[tuple[int, str]] = []
    cur: list[str] = []
    cur_path: tuple[str, ...] = ()
    for line in text.replace("\r\n", "\n").split("\n"):
        m = _HEADING.match(line)
        if m:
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
    out: list[ChunkSpec] = []
    for sec_path, lines in sections:
        body = "\n".join(lines).strip()
        if len(body) <= limit:
            out.append(ChunkSpec(index=len(out), section_path=sec_path, body=body))
            continue
        paras = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
        buf = ""
        for p in paras:
            pieces = [p] if len(p) <= limit else _split_long(p, limit)
            for piece in pieces:
                if buf and len(buf) + 2 + len(piece) > limit:
                    out.append(ChunkSpec(index=len(out), section_path=sec_path, body=buf))
                    buf = ""
                buf = f"{buf}\n\n{piece}" if buf else piece
        if buf:
            out.append(ChunkSpec(index=len(out), section_path=sec_path, body=buf))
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


def start_rulebook_import(
    uow: Any,
    data: bytes,
    *,
    filename: str,
    config: ImportConfig | None = None,
    into_world_id: str | None = None,
    name: str | None = None,
    pdf: PdfTextExtractor | None = None,
    files: FileStore | None = None,
    allow_pdf: bool | None = None,
) -> ImportJob:
    config = config or ImportConfig()
    ext = check_upload(filename, data, config, allow_pdf=allow_pdf)
    pdf_allowed = config.allow_pdf if allow_pdf is None else allow_pdf
    if ext == "pdf":
        if pdf is None:
            raise invalid("PDF 导入需要安装 fireside[pdf-import]", {"filename": filename})
        text = pdf.extract(data)
    else:
        text = decode_text(data, filename=filename)
    if ext == "json":
        try:
            obj = json.loads(text)
        except json.JSONDecodeError:
            obj = None
        if isinstance(obj, dict) and "fireside_exchange" in obj:
            raise invalid("这是 Fireside 交换文档，请用模组加载入口", {"filename": filename})
    specs = split_chunks(text, limit=config.chunk_max_chars)
    if not specs:
        raise invalid("文件里没有可以读取的文字", {"filename": filename})
    mode = "merge" if into_world_id else "new_world"
    mime = {"pdf": "application/pdf", "json": "application/json"}.get(
        ext, "text/markdown" if ext in ("md", "markdown") else "text/plain"
    )
    job = new_job(
        uow,
        kind="rulebook",
        mode=mode,
        filename=filename,
        data=data,
        mime=mime,  # type: ignore[arg-type]
        allow_pdf=pdf_allowed,
        title=name,
    )
    if into_world_id:
        world_app.get_world(uow, into_world_id)
        world_id = into_world_id
    else:
        w = world_app.create_world(
            uow, name=name or PurePath(filename).stem or "导入的世界", origin=Origin(kind="imported", source_ref=job.id)
        )
        world_id = w.id
    if files is not None:
        ref = files.put(job.id, f"source.{ext}", data, mime)
        job = replace(job, source=replace(job.source, stored_ref=ref))
    job = replace(job, world_id=world_id, stats=replace(job.stats, chunks_total=len(specs))).to(
        "parsing", uow.clock.now()
    )
    uow.imports.add_job(job)
    uow.imports.upsert_chunks(
        [Chunk(job_id=job.id, index=s.index, section_path=s.section_path, text=s.text, sha256=s.sha256) for s in specs]
    )
    progress(uow, job, "parsing")
    logger.info("rulebook import started job=%s world=%s chunks=%d", job.id, world_id, len(specs))
    return job


# ====================================================================== step
def _excerpt(chunk: Chunk, span: Any) -> str:
    if span is not None and 0 <= span.start < span.end <= len(chunk.text):
        return chunk.text[span.start : span.end]
    return chunk.text[:200]


class RulebookImporter:
    kind = "rulebook"
    accepts = TEXT_EXTS | {"pdf"}

    def __init__(self, extractor: Extractor) -> None:
        self.extractor = extractor

    # ---------------------------------------------------------------- 读
    def _prepare(
        self, uow_factory: Callable[..., Any], job_id: str
    ) -> tuple[ImportJob, Chunk | None, ExtractionContext | None]:
        with uow_factory(readonly=True) as u:
            job = get_job(u, job_id)
            if job.status != "parsing":
                return job, None, None
            chunk = u.imports.next_pending_chunk(job_id)
            if chunk is None:
                return job, None, None
            w = u.worlds.get(job.world_id) if job.world_id else None
            if w is None:
                return job, chunk, None
            known = [e.name for e in u.entities.list(job.world_id)]
            known += [
                it.entity.name
                for it in u.imports.list_items(job_id, kind="entity", limit=10_000)
                if it.entity and it.status in ("proposed", "accepted")
            ]
            ctx = ExtractionContext(
                world_name=w.name,
                known_entities=tuple(dict.fromkeys(known)),
                section_path=chunk.section_path,
                job_id=job_id,
                world_id=job.world_id,
            )
            return job, chunk, ctx

    def step(self, uow_factory: Callable[..., Any], job_id: str) -> bool:
        """处理一块；返回是否还有下一块。"""
        job, chunk, ctx = self._prepare(uow_factory, job_id)
        if job.status != "parsing":
            logger.info("rulebook step skipped job=%s status=%s", job_id, job.status)
            return False
        if chunk is None:
            with uow_factory() as u:
                cur = get_job(u, job_id)
                cur = cur.to("proposed", u.clock.now())
                u.imports.update_job(cur)
                progress(u, cur, "proposed")
                u.commit()
            logger.info(
                "rulebook parsing finished job=%s done=%d failed=%d",
                job_id,
                cur.stats.chunks_done,
                cur.stats.chunks_failed,
            )
            return False
        if ctx is None:
            with uow_factory() as u:
                u.imports.update_job(
                    get_job(u, job_id).failed(
                        u.clock.now(), ErrorCode.E_NOT_FOUND.value, "目标世界已不存在", chunk.index
                    )
                )
                u.commit()
            logger.warning("rulebook job=%s target world gone; job failed", job_id)
            return False
        try:
            out = self.extractor.extract_rulebook(chunk.text, ctx)  # 模型调用：不在任何写事务内
        except ProviderError as exc:
            if exc.code == ErrorCode.E_MODEL_OUTPUT_INVALID:
                return self._chunk_failed(uow_factory, job_id, chunk, exc.message)
            with uow_factory() as u:
                cur = get_job(u, job_id).with_stats(u.clock.now(), extract_calls=1)
                u.imports.update_job(cur.failed(u.clock.now(), exc.code.value, exc.message, chunk.index))
                u.commit()
            logger.warning(
                "rulebook job=%s provider failure at chunk=%d (%s); cursor kept", job_id, chunk.index, exc.code
            )
            return False
        except (DomainError, ValueError) as exc:
            return self._chunk_failed(uow_factory, job_id, chunk, str(exc))
        with uow_factory() as u:
            self._write(u, job_id, chunk, out)
            u.commit()
        return True

    def _chunk_failed(self, uow_factory: Callable[..., Any], job_id: str, chunk: Chunk, error: str) -> bool:
        with uow_factory() as u:
            u.imports.mark_chunk(job_id, chunk.index, "failed", error[:500])
            cur = get_job(u, job_id).with_stats(u.clock.now(), chunks_failed=1, extract_calls=1)
            cur = replace(cur, cursor=replace(cur.cursor, next_chunk_index=chunk.index + 1))
            u.imports.update_job(cur)
            progress(u, cur, "parsing")
            u.commit()
        logger.warning("rulebook chunk failed job=%s chunk=%d: %s", job_id, chunk.index, error[:200])
        return True

    # ---------------------------------------------------------------- 写
    def _write(self, u: Any, job_id: str, chunk: Chunk, out: RulebookExtraction) -> None:
        job = get_job(u, job_id)
        now = u.clock.now()
        world_id = job.world_id
        names = NameIndex(u.entities.list(world_id))
        for it in u.imports.list_items(job_id, kind="entity", limit=10_000):
            if it.entity and it.status in ("proposed", "accepted"):
                names.add(it.id, it.entity.kind, it.entity.name, it.entity.aliases)
        world_facts = effective_world_facts(u, world_id)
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
                profile=e.profile.model_dump() if e.profile else None,
            )
            items.append(make_item(job, now, entity=p, chunk_index=chunk.index))
        new_names = NameIndex(u.entities.list(world_id))  # 仅已落库实体用于冲突判断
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
            if key in seen_keys or duplicate_of(u, world_id, p) is not None or u.imports.items_by_dedupe(job_id, key):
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
        u.imports.add_items(items)
        u.imports.mark_chunk(job_id, chunk.index, "done")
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
        u.imports.update_job(cur)
        progress(u, cur, "parsing")
        logger.info(
            "rulebook chunk done job=%s chunk=%d entities=%d facts=%d items=%s",
            job_id,
            chunk.index,
            len(out.entities),
            len(out.facts),
            st,
        )
