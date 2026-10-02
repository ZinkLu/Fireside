"""T-IMP-05/06/07/09/10/11/13：规则书导入（切块、续跑、失败块、策略）。"""

from __future__ import annotations

import pytest
from fireside_kernel.errors import DomainError
from fireside_kernel.events import ImportProgressed
from fireside_kernel.text import normalize_statement
from fireside_store.testing import make_env
from fireside_world.application import worlds

from fireside_import import (
    ImportConfig,
    RulebookImporter,
    accept_items,
    continue_import,
    get_import,
    resume_import,
    split_chunks,
    start_rulebook_import,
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


def test_chunker_rules():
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


def test_normalize_statement():
    assert normalize_statement("  守卫  位于 雾郡。") == normalize_statement("守卫 位于 雾郡")
    assert normalize_statement("ABC！") == normalize_statement("abc")
    assert normalize_statement("守卫在门口") != normalize_statement("守卫在城外")


def _start(env, data=BOOK.encode(), filename="book.md", **kw):
    with env.uow() as u:
        job = start_rulebook_import(u, data, filename=filename, **kw)
        u.commit()
    return job


def test_rulebook_full_flow_with_failed_chunk(extractor_cls):
    env = make_env()
    job = _start(env, name="雾郡规则书")
    assert job.status == "parsing" and job.stats.chunks_total == 5
    ex = extractor_cls(fail_on={2})
    done = continue_import(env.uow, job.id, RulebookImporter(ex))
    assert done.status == "proposed"
    assert done.stats.chunks_done == 4 and done.stats.chunks_failed == 1 and len(ex.calls) == 5
    progress = [e for e in env.events if isinstance(e, ImportProgressed) and e.import_id == job.id]
    assert len(progress) >= 6 and progress[-1].stage == "proposed"
    with env.uow(readonly=True) as u:
        view = get_import(u, job.id, status="proposed")
        ents = [i for i in view.items if i.kind == "entity"]
        assert sorted(i.entity.name for i in ents) == ["守卫", "雾郡"]  # 跨块去重
        facts_ = [i for i in view.items if i.kind == "fact"]
        assert all(i.source_excerpt for i in facts_)
        dups = get_import(u, job.id, status="rejected").items
        assert dups and all(i.reason == "duplicate" for i in dups)  # "守卫位于雾郡" 后续块重复
    with env.uow() as u:
        out = accept_items(u, job.id)
        u.commit()
    assert out.status == "done"
    with env.uow(readonly=True) as u:
        fs = u.facts.by_world(job.world_id)
        assert fs and all(
            f.layer == "world" and f.provenance.author_role == "importer" and f.provenance.import_job_id == job.id
            for f in fs
        )
        guard = next(f for f in fs if f.statement == "守卫位于雾郡")
        assert guard.structured is not None and guard.structured.predicate == "located_in"
        w = u.worlds.get(job.world_id)
        assert w.name == "雾郡规则书" and w.origin.kind == "imported"
    # 之后导出模组包含它们
    from fireside_export import ExportOptions, ExportTarget, build_document

    with env.uow(readonly=True) as u:
        doc, *_ = build_document(
            u,
            kind="module",
            target=ExportTarget(world_id=job.world_id),
            fmt="json",
            options=ExportOptions(),
            export_id="exp_x",
        )
    assert "守卫位于雾郡" in {f["statement"] for f in doc["facts"]}


def test_resume_after_kill_does_not_redo_chunks(extractor_cls):
    env = make_env()
    job = _start(env)
    ex = extractor_cls()
    imp = RulebookImporter(ex)
    mid = continue_import(env.uow, job.id, imp, max_steps=4)  # 第 4 块后"杀进程"
    assert mid.status == "parsing" and mid.stats.chunks_done == 4 and mid.cursor.next_chunk_index == 4
    ex2 = extractor_cls()
    done = continue_import(env.uow, job.id, RulebookImporter(ex2))
    assert done.status == "proposed" and len(ex2.calls) == 1 and done.stats.chunks_done == 5
    assert done.stats.extract_calls == 5


def test_provider_unavailable_then_resume(extractor_cls):
    env = make_env()
    job = _start(env)
    ex = extractor_cls(unavailable_on={1})
    failed = continue_import(env.uow, job.id, RulebookImporter(ex))
    assert failed.status == "failed" and failed.error.code == "E_PROVIDER_UNAVAILABLE"
    assert failed.cursor.next_chunk_index == 1
    with env.uow() as u:
        resume_import(u, job.id)
        u.commit()
    done = continue_import(env.uow, job.id, RulebookImporter(ex))
    assert done.status == "proposed" and done.stats.chunks_done == 5


def test_pdf_policy(extractor_cls):
    env = make_env()
    with env.uow() as u, pytest.raises(DomainError) as ei:
        start_rulebook_import(u, b"%PDF-1.4", filename="book.pdf")
    assert ei.value.code.value == "E_IMPORT_POLICY"
    with env.uow(readonly=True) as u:
        assert u.imports.list_jobs() == [] and u.worlds.list() == []

    class FakePdf:
        def extract(self, data):
            return "# 总则\n雾中会迷路。"

    job = _start(env, data=b"%PDF-1.4", filename="book.pdf", config=ImportConfig(allow_pdf=True), pdf=FakePdf())
    assert job.status == "parsing" and job.policy_snapshot.allow_pdf
    with env.uow() as u, pytest.raises(DomainError) as ei:
        start_rulebook_import(u, b"%PDF", filename="book.pdf", config=ImportConfig(allow_pdf=True))
    assert ei.value.code.value == "E_IMPORT_INVALID"


def test_upload_checks():
    env = make_env()
    for data, name, code in (
        (b"x", "a.docx", "E_IMPORT_INVALID"),
        (b'{"fireside_exchange": "1.1", "kind": "module"}', "m.json", "E_IMPORT_INVALID"),
        (b"x" * (2 * 1024 * 1024), "a.txt", "E_PAYLOAD_TOO_LARGE"),
    ):
        with env.uow() as u, pytest.raises(DomainError) as ei:
            start_rulebook_import(u, data, filename=name, config=ImportConfig(max_upload_mb=1))
        assert ei.value.code.value == code
    gb = "# 总则\n雾中会迷路。".encode("gb18030")
    assert _start(env, data=gb, filename="gb.txt").stats.chunks_total == 1


def test_merge_into_existing_world_conflict(extractor_cls):
    env = make_env()
    from fireside_kernel.triple import Triple
    from fireside_world.application import entities, facts

    with env.uow() as u:
        w = worlds.create_world(u, name="旧世界")
        g = entities.create_entity(u, w.id, kind="character", name="守卫")
        p = entities.create_entity(u, w.id, kind="place", name="门口")
        entities.create_entity(u, w.id, kind="place", name="雾郡")
        facts.create_handwritten_fact(
            u, w.id, statement="守卫在门口", structured=Triple(subject=g.id, predicate="located_in", object=p.id)
        )
        u.commit()
    job = _start(env, data="# 总则\n雾中会迷路。".encode(), filename="r.md", into_world_id=w.id)
    done = continue_import(env.uow, job.id, RulebookImporter(extractor_cls()))
    assert done.world_id == w.id and done.stats.items_conflicted == 1
    with env.uow(readonly=True) as u:
        assert not [i for i in get_import(u, job.id, kind="entity").items]  # 实体已存在，不再提出
