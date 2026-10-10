"""T-EXP-06/07/08/09/10/11/12/13/14/15/16/17/20：渲染、锚点、零模型调用、润色、预览、后台任务。"""

from __future__ import annotations

import io
import importlib
import asyncio
import json
import os
import re
import subprocess
import zipfile
from pathlib import Path

import pytest
from fireside_export import (
    ExportOptions,
    ExportProjectionService,
    ExportService,
    LlmProseGateway,
    RendererRegistry,
    compose_tree,
)
from fireside_export.domain.tree import unanchored_blocks
from fireside_export.glossary import find_forbidden
from fireside_export.renderers import BundleRenderer, FoundryRenderer
from fireside_kernel.events import ExportReady
from fireside_kernel.text import act_no_zh

ANCHOR_MD = re.compile(r"<!-- (fact|event|entity|world|act|annotation):([A-Za-z0-9_]+) -->")
ANCHOR_HTML = re.compile(r'data-(fact|event|entity|world|act|annotation)-id="([^"]+)"')


async def _export(p, store, fmt, kind="module", **opt):
    target = {"world_id": p.sd.world_id} if kind == "module" else {"branch_id": p.sd.branch_id}
    svc = await p.env.load(ExportService)
    async with p.env.write():
        job = await svc.create_export(kind=kind, target=target, format=fmt, options=ExportOptions(**opt))
    return job


def _text(store, job):
    return store.read(job.artifact_ref).decode("utf-8")


async def _exists(u, kind, id_):
    repo = {"fact": u.facts, "event": u.events, "entity": u.entities, "world": u.worlds, "act": u.acts}[kind]
    return await repo.get(id_) is not None


@pytest.mark.parametrize("kind", ["module", "script"])
async def test_anchors_resolve_to_records(played, store, kind):
    p = played
    md = _text(store, await _export(p, store, "markdown", kind))
    html = _text(store, await _export(p, store, "html", kind))
    found = ANCHOR_MD.findall(md) + [(k, i) for k, ids in ANCHOR_HTML.findall(html) for i in ids.split()]
    assert found
    async with p.env.read() as u:
        for k, i in found:
            assert await _exists(u, k, i), (k, i)


async def test_every_block_has_anchor(played):
    p = played
    proj = await p.env.load(ExportProjectionService)
    async with p.env.read() as u:
        from fireside_export import build_module_document, build_script_document

        m = build_module_document(
            await proj.gather_module(p.sd.world_id),
            export_id="exp_a",
            options=ExportOptions(),
            generated_at=u.clock.now(),
        )
        s = build_script_document(
            await proj.gather_script(p.sd.branch_id),
            export_id="exp_b",
            options=ExportOptions(),
            generated_at=u.clock.now(),
        )
    assert unanchored_blocks(compose_tree(m, ExportOptions())) == []
    assert unanchored_blocks(compose_tree(s, ExportOptions(include_ooc=True))) == []


async def test_markdown_module_layers(played, store):
    p = played
    md = _text(store, await _export(p, store, "markdown"))
    assert md.startswith("# 灰港 · 模组")
    assert "> 周衡与李四是宿敌" in md
    assert "<details><summary>" in md and "周衡是签字人之一" in md
    assert "<!-- fact:" in md
    player = _text(store, await _export(p, store, "markdown", gm_notes=False))
    assert "<details>" not in player and "周衡是签字人之一" not in player


async def test_markdown_script_formatting(played, store):
    p = played
    md = _text(store, await _export(p, store, "markdown", "script"))
    assert "# 长夜的信（正传）" in md
    assert "## 第一幕 · 档案房的邻居" in md
    assert "**夜 · 内 · 城南酒馆**" in md
    assert "*雾从海上漫进来，酒馆里只剩三个人。*" in md
    assert "**张三**：「今晚的茶有点苦。」" in md
    assert "李四 把杯子推到一边。" in md
    assert "〔" in md and "〕" in md
    assert "### 私下 · 李四与周衡" in md
    assert "> ▸ " in md
    assert "自第二幕不再作数" in md
    assert "<!-- event:" in md


async def test_html_print_css_and_anchors(played, store):
    p = played
    html = _text(store, await _export(p, store, "html", "script"))
    for needle in ("@page", ".gm-notes", "break-before: page", "data-event-id=", "data-entity-id=", "data-fact-id="):
        assert needle in html
    assert html.count('class="body act"') == 2


@pytest.mark.parametrize("kind", ["module", "script"])
async def test_readable_layers_have_no_forbidden_words(played, store, kind):
    p = played
    for fmt in ("markdown", "html"):
        out = _text(store, await _export(p, store, fmt, kind))
        assert find_forbidden(out) == [], (fmt, find_forbidden(out))


async def test_zero_model_calls_when_polish_off(played, store, gateway_cls):
    p = played
    gw = gateway_cls(fail=True)
    prose = LlmProseGateway(gw)
    for fmt in ("json", "markdown", "html", "bundle"):
        for kind in ("module", "script"):
            job = await _export(p, store, fmt, kind)
            assert job.status == "ready" and job.snapshot.llm_calls == 0
    job = await _export(p, store, "foundry")
    assert job.status == "queued"
    done = await (await p.env.load(ExportService)).render_export(job.id, prose=prose)
    assert done.status == "ready" and done.snapshot.llm_calls == 0
    assert gw.calls == []


def test_provenance_note_passes_glossary():
    """T-EXP-12 的补充：JSON 交换文档里的出处说明也是用户可读文案，过禁用词表。"""
    from fireside_export.application.projections import provenance_note

    assert not find_forbidden(provenance_note(True))
    assert not find_forbidden(provenance_note(False))


async def test_polish_on_uses_render_prose_and_keeps_anchors(played, store, gateway_cls):
    p = played

    def mutate(i, b):
        if i == 0:
            b["anchor_ids"] = ["fct_wrong"]  # 锚点不一致 → 丢弃，保留原文
        return "润色·" + b["text"]

    gw = gateway_cls(mutate=mutate)
    job = await _export(p, store, "markdown", "script", prose_polish=True)
    assert job.status == "queued"
    doc = json.loads(store.read(job.document_ref))
    assert "prose_polish=true" in doc["provenance_note"]
    done = await (await p.env.load(ExportService)).render_export(job.id, prose=LlmProseGateway(gw))
    assert done.status == "ready" and done.snapshot.llm_calls == len(gw.calls) >= 1
    assert {purpose for purpose, _ in gw.calls} == {"render_prose"}
    md = _text(store, done)
    assert "润色·" in md
    assert "**张三**：「今晚的茶有点苦。」" in md  # 台词不动
    assert any(isinstance(e, ExportReady) and e.export_id == job.id for e in p.env.events)


async def test_polish_gateway_failure_degrades(played, store, gateway_cls):
    p = played
    job = await _export(p, store, "html", prose_polish=True)
    done = await (await p.env.load(ExportService)).render_export(job.id, prose=LlmProseGateway(gateway_cls(fail=True)))
    assert done.status == "ready" and done.snapshot.polish_note and done.snapshot.llm_calls >= 1


async def test_pdf_missing_dependency(played, store, monkeypatch):
    original_import = importlib.import_module

    def without_weasyprint(name, package=None):
        if name == "weasyprint":
            raise ImportError("optional PDF adapter unavailable")
        return original_import(name, package)

    monkeypatch.setattr(importlib, "import_module", without_weasyprint)
    p = played
    job = await _export(p, store, "pdf")
    done = await (await p.env.load(ExportService)).render_export(job.id)
    assert done.status == "failed" and done.error.code == "E_EXPORT_FAILED"
    assert "fireside[pdf]" in done.error.message and done.error.renderer == "pdf"
    # 文档仍可预览
    assert "<html" in await preview_export_helper(p, store, done.id)


async def test_pdf_optional_adapter_renders_real_document(played, store):
    try:
        importlib.import_module("weasyprint")
        pypdf = importlib.import_module("pypdf")
    except (ImportError, OSError) as exc:
        if os.environ.get("FIRESIDE_REQUIRE_PDF") == "1":
            pytest.fail(f"Required PDF adapter or native libraries missing: {exc}")
        pytest.skip("Install PDF extras and native Pango libraries for PDF integration")
    job = await _export(played, store, "pdf", "script")
    done = await (await played.env.load(ExportService)).render_export(job.id)
    assert done.status == "ready", done.error
    data = store.read(done.artifact_ref)
    assert data.startswith(b"%PDF-")
    document = pypdf.PdfReader(io.BytesIO(data))
    assert document.pages
    text = "\n".join(page.extract_text() for page in document.pages)
    assert "今晚的茶有点苦" in text


async def preview_export_helper(p, store, job_id):
    svc = await p.env.load(ExportService)
    async with p.env.read():
        return await svc.preview_export(job_id)


async def test_preview_cached(played, store):
    p = played
    job = await _export(p, store, "json")
    first = await preview_export_helper(p, store, job.id)
    path = store.path(f"{job.id}/preview.html")
    mtime = path.stat().st_mtime_ns
    assert await preview_export_helper(p, store, job.id) == first
    assert path.stat().st_mtime_ns == mtime


async def test_download_and_unknown_format(played, store):
    p = played
    job = await _export(p, store, "json")
    svc = await p.env.load(ExportService)
    async with p.env.read():
        d = await svc.open_download(job.id)
        assert d.mime == "application/json" and json.loads(d.stream.read())["kind"] == "module"
        d.stream.close()
        assert (await svc.get_export(job.id)).status == "ready"
    from fireside_kernel.errors import ValidationError

    with pytest.raises(ValidationError):
        async with p.env.write():
            await svc.create_export(kind="module", target={"world_id": p.sd.world_id}, format="epub")


async def test_interrupted_rendering_marked_failed(played, store):
    p = played
    job = await _export(p, store, "foundry")
    async with p.env.write() as u:
        await u.exports.update(job.rendering(u.clock.now()))
    svc = await p.env.load(ExportService)
    async with p.env.write():
        assert await svc.interrupt_unfinished() == [job.id]
    async with p.env.read():
        j = await svc.get_export(job.id)
        assert j.status == "failed" and j.error.code == "E_INTERRUPTED"
    assert "<html" in await preview_export_helper(p, store, job.id)


async def test_foundry_zip(played, store, tmp_path):
    p = played
    job = await _export(p, store, "foundry")
    done = await (await p.env.load(ExportService)).render_export(job.id)
    zf = zipfile.ZipFile(io.BytesIO(store.read(done.artifact_ref)))
    names = zf.namelist()
    assert "module.json" in names and "README-INSTALL.md" in names
    manifest = json.loads(zf.read("module.json"))
    assert manifest["compatibility"]["minimum"] == 11 and {pk["type"] for pk in manifest["packs"]} == {
        "JournalEntry",
        "Actor",
    }
    journals = [json.loads(zf.read(n)) for n in names if n.startswith("packs-src/journal/")]
    # 官方 CLI 按 _key 编译 LevelDB，缺失会静默跳过；嵌套 pages 也须带完整键。
    assert all(j["_key"] == f"!journal!{j['_id']}" for j in journals)
    assert all(pg["_key"] == f"!journal.pages!{j['_id']}.{pg['_id']}" for j in journals for pg in j["pages"])
    gm_pages = [pg for j in journals for pg in j["pages"] if pg["ownership"]["default"] == 0]
    assert gm_pages and any("周衡是签字人之一" in pg["text"]["content"] for pg in gm_pages)
    player_pages = [pg for j in journals for pg in j["pages"] if pg["ownership"]["default"] != 0]
    assert all("周衡是签字人之一" not in pg["text"]["content"] for pg in player_pages)
    actors = [json.loads(zf.read(n)) for n in names if n.startswith("packs-src/actors/")]
    assert all(a["_key"] == f"!actors!{a['_id']}" for a in actors)
    assert len(actors) == 3 and all("attributes" not in a["system"] for a in actors)
    assert "AI" not in manifest["description"]
    cli_entry = os.environ.get("FIRESIDE_FOUNDRY_CLI")
    if cli_entry:
        module_directory = tmp_path / "foundry-module"
        await asyncio.to_thread(zf.extractall, module_directory)
        smoke = Path(__file__).resolve().parents[4] / "scripts" / "smoke_foundry.mjs"
        result = await asyncio.to_thread(
            subprocess.run,
            ["node", str(smoke), cli_entry, str(module_directory.resolve())],
            cwd=module_directory,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        counts = {pack["type"]: pack["documents"] for pack in json.loads(result.stdout)["packs"]}
        assert counts == {"JournalEntry": len(journals), "Actor": len(actors)}


async def test_bundle_packs_dedup_assets():
    sha = "a" * 64

    class Blobs:
        def read(self, ref):
            return b"IMG" + ref.encode()

    doc = {
        "id": "exp_1",
        "kind": "module",
        "world": {"name": "灰港"},
        "assets": [
            {"id": "med_1", "sha256": sha, "mime": "image/webp", "filename": f"assets/{sha}.webp"},
            {"id": "med_2", "sha256": sha, "mime": "image/webp", "filename": f"assets/{sha}.webp"},
        ],
    }
    art = await BundleRenderer(Blobs()).render(doc, None, ExportOptions())
    zf = zipfile.ZipFile(io.BytesIO(art.data))
    assert sorted(zf.namelist()) == ["assets/" + sha + ".webp", "document.json"]
    gen = dict(doc, assets=[dict(doc["assets"][0], provenance={"kind": "generated"})])
    from fireside_export.domain.tree import RenderTree, TreeMeta

    tree = RenderTree(title="灰港 · 模组", meta=TreeMeta(kind="module", world="灰港", generated_at=""))
    fz = zipfile.ZipFile(io.BytesIO((await FoundryRenderer().render(gen, tree, ExportOptions())).data))
    assert "AI 生成" in json.loads(fz.read("module.json"))["description"]


async def test_registry_formats():
    reg = RendererRegistry.default(load_entry_points=False)
    assert reg.formats() == ["bundle", "foundry", "html", "json", "markdown", "pdf"]


async def test_cn_ordinal():
    assert [act_no_zh(n) for n in (1, 10, 12, 21)] == ["第一幕", "第十幕", "第十二幕", "第二十一幕"]
