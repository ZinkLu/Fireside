"""T-IMP-05/06/07/09/10/11/13：规则书导入（切块、续跑、失败块、策略）。"""

from __future__ import annotations

import pytest
from fireside_kernel.errors import DomainError
from fireside_kernel.events import ImportProgressed
from fireside_kernel.text import normalize_statement
from fireside_world.application import EntityService, FactService, WorldService

from fireside_import import (
    ImportConfig,
    ImportReviewService,
    ImportRunnerService,
    RulebookImporter,
    RulebookImportService,
    split_chunks,
)

LONG = "\n\n".join(f"第{i}段规则说明。" + "雾" * 590 for i in range(6))  # ≈ 3600 字 → 2 块
BOOK = f"""# 总则
所有人在雾中行走都会迷路。

# 地理
## 雾郡
{LONG}

## 港口
港口夜里关闭。

# 势力
港务署管着进出船只。
"""


async def test_chunker_rules():
    chunks = split_chunks(BOOK)
    paths = [c.section_path for c in chunks]
    assert paths[0] == ("总则",)
    assert ("地理", "雾郡") in paths and ("地理", "港口") in paths and ("势力",) in paths
    assert all(len(c.body) <= 2000 for c in chunks)
    assert sum(1 for p in paths if p == ("地理", "雾郡")) == 2
    assert chunks[1].text.startswith("【地理 / 雾郡】")
    assert [c.sha256 for c in split_chunks(BOOK)] == [c.sha256 for c in chunks]
    one = split_chunks("句子。" * 900)  # 单段超长 → 按句切
    assert len(one) == 2 and all(len(c.body) <= 2000 for c in one)
    assert len(split_chunks("没有标点" * 1000)) == 2  # 单句超长 → 硬切


def test_rulebook_keeps_chapter_like_sentences_as_body_text():
    """规则书只按 Markdown 标题切节：以「第N回合」「第一部分」「Part 2」开头的短段落是正文，不能被当成标题吞掉。"""
    text = """# 战斗规则
每个回合分为三个阶段。
第三回合开始时，所有玩家重新掷先攻。
第一部分装备在开局时发放。
Part 2 of the rules covers magic.
## 伤害
伤害按武器骰计算。
"""
    chunks = split_chunks(text)
    assert [c.section_path for c in chunks] == [("战斗规则",), ("战斗规则", "伤害")]
    body = chunks[0].body
    for line in (
        "第三回合开始时，所有玩家重新掷先攻。",
        "第一部分装备在开局时发放。",
        "Part 2 of the rules covers magic.",
    ):
        assert line in body


async def test_normalize_statement():
    assert normalize_statement("  守卫  位于 雾郡。") == normalize_statement("守卫 位于 雾郡")
    assert normalize_statement("ABC！") == normalize_statement("abc")
    assert normalize_statement("守卫在门口") != normalize_statement("守卫在城外")


async def _start(env, data=BOOK.encode(), filename="book.md", **kw):
    svc = await env.load(RulebookImportService)
    async with env.write():
        job = await svc.start_rulebook_import(data, filename=filename, **kw)
    return job


async def _importer(env, ex):
    """每个测试一个抽取替身：另造导入器实例（不进容器缓存）。"""
    return await RulebookImporter.construct(env.container, extractor=ex)


async def _continue(env, job_id, importer, **kw):
    return await (await env.load(ImportRunnerService)).continue_import(job_id, importer, **kw)


async def test_rulebook_full_flow_with_failed_chunk(env, extractor_cls):
    job = await _start(env, name="雾郡规则书")
    assert job.status == "parsing" and job.stats.chunks_total == 5
    ex = extractor_cls(fail_on={2})
    done = await _continue(env, job.id, await _importer(env, ex))
    assert done.status == "proposed"
    assert done.stats.chunks_done == 4 and done.stats.chunks_failed == 1 and len(ex.calls) == 5
    progress = [e for e in env.events if isinstance(e, ImportProgressed) and e.import_id == job.id]
    assert len(progress) >= 6 and progress[-1].stage == "proposed"
    review = await env.load(ImportReviewService)
    async with env.read():
        view = await review.get_import(job.id, status="proposed")
        ents = [i for i in view.items if i.kind == "entity"]
        assert sorted(i.entity.name for i in ents) == ["守卫", "雾郡"]  # 跨块去重
        facts_ = [i for i in view.items if i.kind == "fact"]
        assert all(i.source_excerpt for i in facts_)
        dups = (await review.get_import(job.id, status="rejected")).items
        assert dups and all(i.reason == "duplicate" for i in dups)  # "守卫位于雾郡" 后续块重复
    async with env.write():
        out = await review.accept_items(job.id)
    assert out.status == "done"
    async with env.read() as u:
        fs = await u.facts.by_world(job.world_id)
        assert fs and all(
            f.layer == "world" and f.provenance.author_role == "importer" and f.provenance.import_job_id == job.id
            for f in fs
        )
        guard = next(f for f in fs if f.statement == "守卫位于雾郡")
        assert guard.structured is not None and guard.structured.predicate == "located_in"
        w = await u.worlds.get(job.world_id)
        assert w.name == "雾郡规则书" and w.origin.kind == "imported"
    # 之后导出模组包含它们
    from fireside_export import ExportOptions, ExportService, ExportTarget

    exports = await env.load(ExportService)
    async with env.read():
        doc = (
            await exports.build_document(
                kind="module",
                target=ExportTarget(world_id=job.world_id),
                fmt="json",
                options=ExportOptions(),
                export_id="exp_x",
            )
        ).doc
    assert "守卫位于雾郡" in {f["statement"] for f in doc["facts"]}


async def test_resume_after_kill_does_not_redo_chunks(env, extractor_cls):
    job = await _start(env)
    ex = extractor_cls()
    imp = await _importer(env, ex)
    mid = await _continue(env, job.id, imp, max_steps=4)  # 第 4 块后"杀进程"
    assert mid.status == "parsing" and mid.stats.chunks_done == 4 and mid.cursor.next_chunk_index == 4
    ex2 = extractor_cls()
    done = await _continue(env, job.id, await _importer(env, ex2))
    assert done.status == "proposed" and len(ex2.calls) == 1 and done.stats.chunks_done == 5
    assert done.stats.extract_calls == 5


async def test_provider_unavailable_then_resume(env, extractor_cls):
    job = await _start(env)
    ex = extractor_cls(unavailable_on={1})
    failed = await _continue(env, job.id, await _importer(env, ex))
    assert failed.status == "failed" and failed.error.code == "E_PROVIDER_UNAVAILABLE"
    assert failed.cursor.next_chunk_index == 1
    async with env.write():
        await (await env.load(ImportRunnerService)).resume_import(job.id)
    done = await _continue(env, job.id, await _importer(env, ex))
    assert done.status == "proposed" and done.stats.chunks_done == 5


async def test_pdf_policy(env, extractor_cls):
    with pytest.raises(DomainError) as ei:
        await _start(env, data=b"%PDF-1.4", filename="book.pdf")
    assert ei.value.code.value == "E_IMPORT_POLICY"
    async with env.read() as u:
        assert await u.imports.list_jobs() == [] and await u.worlds.list() == []

    class FakePdf:
        def extract(self, data):
            return "# 总则\n雾中会迷路。"

    job = await _start(env, data=b"%PDF-1.4", filename="book.pdf", config=ImportConfig(allow_pdf=True), pdf=FakePdf())
    assert job.status == "parsing" and job.policy_snapshot.allow_pdf
    with pytest.raises(DomainError) as ei:
        await _start(env, data=b"%PDF", filename="book.pdf", config=ImportConfig(allow_pdf=True))
    assert ei.value.code.value == "E_IMPORT_INVALID"


async def test_upload_checks(env):
    for data, name, code in (
        (b"x", "a.docx", "E_IMPORT_INVALID"),
        (b'{"fireside_exchange": "1.1", "kind": "module"}', "m.json", "E_IMPORT_INVALID"),
        (b"x" * (2 * 1024 * 1024), "a.txt", "E_PAYLOAD_TOO_LARGE"),
    ):
        with pytest.raises(DomainError) as ei:
            await _start(env, data=data, filename=name, config=ImportConfig(max_upload_mb=1))
        assert ei.value.code.value == code
    gb = "# 总则\n雾中会迷路。".encode("gb18030")
    assert (await _start(env, data=gb, filename="gb.txt")).stats.chunks_total == 1


async def test_merge_into_existing_world_conflict(env, extractor_cls):
    from fireside_kernel.triple import Triple

    entities, facts = await env.load(EntityService), await env.load(FactService)
    async with env.write():
        w = await (await env.load(WorldService)).create_world(name="旧世界")
        g = await entities.create_entity(w.id, kind="character", name="守卫")
        p = await entities.create_entity(w.id, kind="place", name="门口")
        await entities.create_entity(w.id, kind="place", name="雾郡")
        await facts.create_handwritten_fact(
            w.id, statement="守卫在门口", structured=Triple(subject=g.id, predicate="located_in", object=p.id)
        )
    job = await _start(env, data="# 总则\n雾中会迷路。".encode(), filename="r.md", into_world_id=w.id)
    done = await _continue(env, job.id, await _importer(env, extractor_cls()))
    assert done.world_id == w.id and done.stats.items_conflicted == 1
    async with env.read():
        review = await env.load(ImportReviewService)
        assert not [i for i in (await review.get_import(job.id, kind="entity")).items]  # 实体已存在，不再提出
