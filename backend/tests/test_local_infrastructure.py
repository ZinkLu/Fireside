"""本地基础设施回归：真实异步 SQLite、离线 provider、权限裁剪与配置重启。"""

import io
import hashlib
import json
import os
import subprocess
import sys
import zipfile
from dataclasses import replace
from importlib import import_module, metadata
from types import SimpleNamespace

import pytest
from fireside_kernel.errors import DomainError
from fireside_export.application.publications import PublicationService
from fireside_export.application.use_cases import ExportService
from fireside_export.domain.job import ExportTarget
from fireside_import.application.common import ImportCommonService
from fireside_export.domain.publication import WorkSource
from fireside_kernel.events import MediaAssetUpdated, MediaBindingChanged
from fireside_llm import CallContext, Message, UsageQuery, build_gateway
from fireside_llm._providers.test import TestAdapter
from fireside_llm.config import LlmConfig
from fireside_llm.models.spec import ModelSpec
from fireside_llm.purposes import Tier
from fireside_llm.providers import ProviderPlugin
from fireside_llm.secrets import SecretsStore
from fireside_media import MediaAssetService, MediaBindingService, Target
from fireside_mediagen._providers.test import MediaTestAdapter
from fireside_mediagen.config import MediagenConfig
from fireside_mediagen.gateway import build_media_gateway
from fireside_mediagen.providers import MediaProviderPlugin
from fireside_mediagen.models.spec import MediaModelSpec, PriceRule
from fireside_mediagen.purposes import Modality, Unit
from fireside_mediagen.types import GenerationRequest, Prompt, MediaCallContext
from fireside_server import Container, load_settings
from fireside_server.composition import CompositionService
from fireside_server.broadcaster import Frame, Viewer
from fireside_server.frame_mapping import FrameMapper
from fireside_store import transaction_scope
from fireside_store.orm.session import close_current_session
from fireside_store.testing import make_env
from fireside_store import Database
from fireside_store.process_lock import DatabaseProcessLock
from fireside_store.workspace_backup import WorkspaceBackup
from fireside_world.domain.model import Knowledge
from PIL import Image
from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.usage import RequestUsage


def test_pdf_extraction_and_limits(tmp_path):
    try:
        import_module("pypdf")
    except ImportError as exc:
        if os.environ.get("FIRESIDE_REQUIRE_PDF") == "1":
            pytest.fail(f"Required PDF adapter missing: {exc}")
        pytest.skip("Install pdf-import extras (uv sync --extra pdf-import) for PDF text extraction")
    from fireside_import.pdf import PypdfTextExtractor
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=300)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
    )
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 20 200 Td (Rules: take a turn.) Tj ET")
    page[NameObject("/Contents")] = stream
    output = io.BytesIO()
    writer.write(output)
    data = output.getvalue()
    (tmp_path / "rules.pdf").write_bytes(data)
    extractor = PypdfTextExtractor()
    assert "Rules: take a turn." in extractor.extract(data)
    extractor.max_content_bytes = 3
    with pytest.raises(DomainError, match="解压后的内容过大"):
        extractor.extract(data)
    with pytest.raises(DomainError, match="无法读取"):
        PypdfTextExtractor().extract(b"bad PDF")


def test_pdf_container_only_installs_adapter_when_enabled(tmp_path):
    from fireside_import.pdf import PypdfTextExtractor

    disabled = Container(load_settings([], home=tmp_path / "disabled", overrides={"model": "test"}))
    enabled = Container(
        load_settings([], home=tmp_path / "enabled", overrides={"model": "test", "policy": {"import_allow_pdf": True}})
    )
    assert disabled.pdf_extractor is None
    assert isinstance(enabled.pdf_extractor, PypdfTextExtractor)


def test_endpoint_settings_reload_without_secret_in_yaml(client, monkeypatch):
    updates = [
        {
            "name": "openai",
            "kinds": ["text", "media"],
            "base_url": "http://localhost:9100/v1",
            "api_key": "test-only-secret-abcdef",
        },
        {"name": "openai_compatible:local-new", "kinds": ["text"], "base_url": "http://localhost:9200/v1"},
        {"name": "comfyui:draw-new", "kinds": ["media"], "base_url": "http://localhost:9300"},
    ]
    response = client.put("/api/v1/settings/providers", json={"providers": updates})
    assert response.status_code == 200, response.text
    home = client.container.home
    assert "test-only-secret" not in (home / "provider-settings.yaml").read_text()
    loaded = load_settings([], home=home)
    assert loaded.llm.providers.openai.base_url == "http://localhost:9100/v1"
    assert loaded.mediagen.providers.openai.base_url == "http://localhost:9100/v1"
    assert any(ep.name == "local-new" for ep in loaded.llm.providers.compatible)
    assert any(ep.name == "draw-new" for ep in loaded.mediagen.providers.comfyui)
    monkeypatch.setenv("FIRESIDE_LLM__PROVIDERS__OPENAI__BASE_URL", "http://localhost:9400/v1")
    assert load_settings([], home=home).llm.providers.openai.base_url == "http://localhost:9400/v1"


@pytest.mark.parametrize("failure_phase", [None, "load", "factory", "directory"])
async def test_plugin_discovery_and_text_call_are_metered(tmp_path, monkeypatch, failure_phase):
    env = await make_env(tmp_path)
    secrets = SecretsStore(tmp_path)
    secrets.set("extra", "test-only-key")

    class ExtraAdapter(TestAdapter):
        name = "extra"

        def list_models(self):
            return [ModelSpec(id="extra:echo", provider="extra", tier=Tier.standard, price_in=0, price_out=0)]

    def model_factory(context, spec, metering):
        def output(messages, info):
            return ModelResponse(parts=[TextPart("plugin reply")], usage=RequestUsage(input_tokens=4, output_tokens=5))

        return FunctionModel(output, model_name=spec.id)

    plugin = ProviderPlugin(name="extra", adapter_factory=lambda ctx: ExtraAdapter(), model_factory=model_factory)

    class ExtraMediaAdapter(MediaTestAdapter):
        name = "extra-media"

        def list_models(self):
            return [
                MediaModelSpec(
                    id="extra-media:image",
                    provider="extra-media",
                    modality=Modality.image,
                    price=PriceRule(unit=Unit.image, usd_micros_per_unit=0),
                )
            ]

    media = MediaProviderPlugin(name="extra-media", adapter_factory=lambda ctx: ExtraMediaAdapter(), requires_key=False)
    entries = {
        "fireside.providers": [
            SimpleNamespace(name="extra", value="test:plugin", load=lambda: plugin),
            SimpleNamespace(name="test", value="test:conflict", load=lambda: replace(plugin, name="test")),
        ],
        "fireside.media_providers": [SimpleNamespace(name="extra-media", value="test:media", load=lambda: media)],
    }
    if failure_phase is not None:

        def broken(*args):
            raise RuntimeError("offline plugin failure")

        class BrokenTextAdapter(TestAdapter):
            name = "broken-text"

            list_models = broken

        class BrokenMediaAdapter(MediaTestAdapter):
            name = "broken-media"

            list_models = broken

        failed_text = ProviderPlugin(
            name="broken-text",
            adapter_factory=broken if failure_phase == "factory" else lambda ctx: BrokenTextAdapter(),
            model_factory=model_factory,
            requires_key=False,
        )
        failed_media = MediaProviderPlugin(
            name="broken-media",
            adapter_factory=broken if failure_phase == "factory" else lambda ctx: BrokenMediaAdapter(),
            requires_key=False,
        )
        entries["fireside.providers"].insert(
            0,
            SimpleNamespace(
                name="broken-text",
                value="test:broken-text",
                load=broken if failure_phase == "load" else lambda: failed_text,
            ),
        )
        entries["fireside.media_providers"].insert(
            0,
            SimpleNamespace(
                name="broken-media",
                value="test:broken-media",
                load=broken if failure_phase == "load" else lambda: failed_media,
            ),
        )
    monkeypatch.setattr(metadata, "entry_points", lambda *, group: entries.get(group, []))
    gw = build_gateway(LlmConfig(), repos=env.repos, transaction=transaction_scope, clock=env.clock, secrets=secrets)
    mgw = build_media_gateway(
        MediagenConfig(), repos=env.repos, transaction=transaction_scope, clock=env.clock, secrets=secrets
    )
    try:
        assert "extra" in gw.adapters.providers()
        assert "extra-media" in mgw.adapters.providers()
        assert gw.adapters("test").name == "test"
        assert mgw.adapters("extra-media") is not None
        assert gw.catalog.get("broken-text:echo") is None
        assert mgw.catalog.get("broken-media:image") is None
        answer, usage = await gw.call(
            "actor_turn", [Message("user", "hello")], ctx=CallContext(model_override="extra:echo")
        )
        assert answer == "plugin reply"
        assert usage.tokens_in == 4 and usage.tokens_out == 5
        records = await env.repos.usage.list(UsageQuery())
        assert len(records) == 1 and records[0].provider == "extra"
        generated = await mgw.generate(
            GenerationRequest(
                purpose="scene",
                prompt=Prompt(text="offline plugin image"),
                ctx=MediaCallContext(model_override="extra-media:image"),
            )
        )
        assert generated.outputs[0].mime == "image/png"
        records = await env.repos.usage.list(UsageQuery())
        assert len(records) == 2 and any(record.provider == "extra-media" for record in records)
        assert (
            "extra"
            not in build_gateway(
                LlmConfig(load_entry_points=False),
                repos=env.repos,
                transaction=transaction_scope,
                clock=env.clock,
                secrets=secrets,
            ).adapters.providers()
        )
    finally:
        gw.close()
        await mgw.aclose()
        await close_current_session()
        await env.db.dispose()


async def test_media_frames_use_visibility_and_redact_scope_changes(tmp_path):
    c = Container(load_settings([], home=tmp_path, overrides={"model": "test", "memory": {"prewarm": False}}))
    await c.start()
    try:
        async with transaction_scope():
            installed, _ = await (await c.load(CompositionService)).install_sample("gray-harbor")
        seats = [seat for seat in await c.repos.seats.by_channel(installed.channel_id) if seat.entity_id]
        a, b = seats[:2]
        image = io.BytesIO()
        Image.new("RGB", (4, 4)).save(image, format="PNG")
        assets = await c.load(MediaAssetService)
        bindings = await c.load(MediaBindingService)
        async with transaction_scope():
            asset = (
                await assets.upload_asset(
                    world_id=installed.world_id, data=image.getvalue(), filename="test.png", declared_mime="image/png"
                )
            ).asset
            binding = (
                await bindings.bind(
                    asset_id=asset.id,
                    target=Target(kind="world", id=installed.world_id),
                    slot="gallery",
                    knowledge=Knowledge(scope="secret", known_by=(a.entity_id,)),
                )
            ).binding
        await c.broadcaster.drain()
        mapper = FrameMapper(c.repos, c.broadcaster, c._media_common)
        spec = (await mapper.map(MediaAssetUpdated(world_id=installed.world_id, asset_id=asset.id)))[0]
        frame = Frame("test", spec.topic, spec.name, spec.data, spec.vis, reducer=spec.reducer)
        av = Viewer(is_author=False, seat_id=a.id, entity_id=a.entity_id)
        bv = Viewer(is_author=False, seat_id=b.id, entity_id=b.entity_id)
        assert asset.id in json.dumps(frame.render(av))
        assert frame.render(bv) is None
        changed = MediaBindingChanged(
            world_id=installed.world_id,
            target_kind="world",
            target_id=installed.world_id,
            slot="gallery",
            old_binding_id=binding.id,
            new_binding_id="new-secret-binding",
            old_knowledge_scope="secret",
            old_known_by=(a.entity_id,),
            new_knowledge_scope="secret",
            new_known_by=(b.entity_id,),
        )
        spec = (await mapper.map(changed))[0]
        frame = Frame("change", spec.topic, spec.name, spec.data, spec.vis, reducer=spec.reducer)
        assert frame.render(av)["payload"]["new"] is None
        assert frame.render(bv)["payload"]["old"] is None
        assert "new-secret-binding" not in json.dumps(frame.render(av))
        assert binding.id not in json.dumps(frame.render(bv))
    finally:
        await close_current_session()
        await c.shutdown()


@pytest.fixture
async def saved_workspace(tmp_path):
    home = tmp_path / "source"
    c = Container(load_settings([], home=home, overrides={"model": "test", "memory": {"prewarm": False}}))
    await c.start()
    try:
        async with transaction_scope():
            installed, _ = await (await c.load(CompositionService)).install_sample("gray-harbor")
            image = io.BytesIO()
            Image.new("RGB", (6, 7)).save(image, format="PNG")
            asset = (
                await (await c.load(MediaAssetService)).upload_asset(
                    world_id=installed.world_id, data=image.getvalue(), filename="backup.png", declared_mime="image/png"
                )
            ).asset
        async with transaction_scope():
            await (await c.load(PublicationService)).create_work(
                kind="module",
                title="备份里的作品",
                description="",
                source=WorkSource(world_id=installed.world_id),
            )
        original_ref = c.import_files.put("original", "source.txt", b"original import", "text/plain")
        async with transaction_scope():
            common = await c.load(ImportCommonService)
            imported = common.new_job(
                kind="module",
                mode="new_world",
                filename="source.txt",
                data=b"original import",
                mime="text/plain",
                world_id=installed.world_id,
            )
            imported = replace(imported, source=replace(imported.source, stored_ref=original_ref))
            await c.repos.imports.add_job(imported)
            await (await c.load(ExportService)).create_export(
                kind="module", target=ExportTarget(world_id=installed.world_id), format="json"
            )
        c.artifacts.put("export-test", "document.json", b'{"retained":true}', "application/json")
        c.publications.put("fixed-version", "bundle.zip", b"publication bytes", "application/zip")
        workspace = WorkspaceBackup(db=c.db, blobs=c.blobs.root, exports=c.artifacts.root, imports=c.import_files.root)
        archive = await workspace.backup(tmp_path / "saved.zip")
        yield workspace, archive, installed, asset
    finally:
        await close_current_session()
        await c.shutdown()


async def test_workspace_round_trip_retains_blobs_originals_and_current_backup(saved_workspace, tmp_path):
    _source, archive, installed, asset = saved_workspace
    target_home = tmp_path / "target"
    target_db = Database(target_home / "fireside.db")
    await target_db.migrate()
    target = WorkspaceBackup(
        db=target_db, blobs=target_home / "blobs", imports=target_home / "imports", exports=target_home / "exports"
    )
    lock = DatabaseProcessLock(target_db.path)
    lock.acquire()
    try:
        before = target_home / "backups" / "before.zip"
        await target.restore(archive, before_backup=before)
        assert before.is_file()
    finally:
        lock.release()
    loaded = Container(load_settings([], home=target_home, overrides={"model": "test", "memory": {"prewarm": False}}))
    await loaded.start()
    try:
        assert (await loaded.repos.worlds.get(installed.world_id)) is not None
        restored_asset = await loaded.repos.media_assets.get(asset.id)
        assert restored_asset.blob_ref == asset.blob_ref
        assert (
            loaded.blobs.read(asset.blob_ref)
            == _source.blobs.joinpath("sha256", asset.blob_ref[:2], asset.blob_ref[2:4], asset.blob_ref).read_bytes()
        )
        assert loaded.import_files.read("original/source.txt") == b"original import"
        assert loaded.artifacts.read("export-test/document.json") == b'{"retained":true}'
        assert loaded.publications.read("fixed-version/bundle.zip") == b"publication bytes"
        works = await loaded.repos.works.all()
        assert len(works) == 1 and works[0].title == "备份里的作品"
        version = (await loaded.repos.work_versions.for_work(works[0].id))[0]
        async with transaction_scope():
            used = await (await loaded.load(PublicationService)).use(version.id)
        assert used.world_id != installed.world_id and used.source_version_id == version.id
    finally:
        await close_current_session()
        await loaded.shutdown()


@pytest.mark.parametrize(
    "damage",
    [
        "hash",
        "version",
        "missing-blob",
        "missing-publication",
        "missing-import",
        "missing-export",
        "database",
        "traversal",
    ],
)
async def test_bad_workspace_package_changes_no_target_files(saved_workspace, tmp_path, damage):
    _source, archive, _installed, _asset = saved_workspace
    target_home = tmp_path / "target"
    db = Database(target_home / "fireside.db")
    await db.migrate()
    target = WorkspaceBackup(
        db=db, blobs=target_home / "blobs", imports=target_home / "imports", exports=target_home / "exports"
    )
    target.blobs.mkdir(parents=True)
    marker = target.blobs / "keep.txt"
    marker.write_text("keep target bytes")
    before_db = db.path.read_bytes()
    with zipfile.ZipFile(archive) as source_zip:
        payloads = {name: source_zip.read(name) for name in source_zip.namelist()}
    manifest = json.loads(payloads["manifest.json"])
    if damage == "hash":
        payloads["imports/original/source.txt"] = b"tampered payload"
    elif damage == "version":
        manifest["version"] = 99
    elif damage == "missing-blob":
        blob_name = next(name for name in payloads if name.startswith("blobs/"))
        payloads.pop(blob_name)
        manifest["files"] = [item for item in manifest["files"] if item["path"] != blob_name]
    elif damage == "missing-publication":
        publication_name = next(
            name for name in payloads if name.startswith("publications/wvr_") and name.endswith("bundle.zip")
        )
        payloads.pop(publication_name)
        manifest["files"] = [item for item in manifest["files"] if item["path"] != publication_name]
    elif damage in ("missing-import", "missing-export"):
        name = (
            "imports/original/source.txt"
            if damage == "missing-import"
            else next(name for name in payloads if name.startswith("exports/exp_") and name.endswith("document.json"))
        )
        payloads.pop(name)
        manifest["files"] = [item for item in manifest["files"] if item["path"] != name]
    elif damage == "database":
        payloads["database/fireside.db"] = b"corrupt sqlite with valid outer manifest"
        row = next(item for item in manifest["files"] if item["path"] == "database/fireside.db")
        row.update(size=len(payloads[row["path"]]), sha256=hashlib.sha256(payloads[row["path"]]).hexdigest())
    else:
        payloads["imports/../escape.txt"] = b"escape"
        manifest["files"].append(
            {"path": "imports/../escape.txt", "size": 6, "sha256": hashlib.sha256(b"escape").hexdigest()}
        )
    payloads["manifest.json"] = json.dumps(manifest).encode()
    damaged = tmp_path / f"bad-{damage}.zip"
    with zipfile.ZipFile(damaged, "w") as output:
        for name, data in payloads.items():
            output.writestr(name, data)
    try:
        with pytest.raises(DomainError):
            await target.restore(damaged, before_backup=tmp_path / "must-not-exist.zip")
        assert db.path.read_bytes() == before_db
        assert marker.read_text() == "keep target bytes"
        assert not (tmp_path / "must-not-exist.zip").exists()
    finally:
        await db.dispose()


async def test_plain_database_restore_rejects_invalid_source_before_backup(tmp_path):
    db = Database(tmp_path / "target.db")
    await db.migrate()
    before = db.path.read_bytes()
    bad = tmp_path / "corrupt.db"
    bad.write_bytes(b"invalid sqlite")
    try:
        with pytest.raises(DomainError):
            await db.restore(bad)
        assert db.path.read_bytes() == before
        assert not list(tmp_path.glob("target.db.bak-*"))
    finally:
        await db.dispose()


async def test_second_container_rejects_same_database_and_preserves_active_tmp(tmp_path):
    db_path = tmp_path / "shared" / "db.sqlite"
    blob_path = tmp_path / "shared" / "blobs"
    overrides = {
        "model": "test",
        "storage": {"db_path": str(db_path), "blobs_dir": str(blob_path)},
        "memory": {"prewarm": False},
    }
    first = Container(load_settings([], home=tmp_path / "first", overrides=overrides))
    await first.start()
    leftover = first.blobs.root / "tmp" / "active-write"
    leftover.write_text("in progress")
    second = Container(load_settings([], home=tmp_path / "second", overrides=overrides))
    try:
        with pytest.raises(DomainError) as exc:
            await second.start()
        assert exc.value.code.value == "E_STORAGE_LOCKED"
        assert leftover.read_text() == "in progress"
    finally:
        await second.shutdown()
        await close_current_session()
        await first.shutdown()
    await second.start()
    await second.shutdown()


def test_process_lock_releases_after_child_process_exits(tmp_path):
    database = tmp_path / "same.db"
    code = "from fireside_store.process_lock import DatabaseProcessLock; import sys; lock=DatabaseProcessLock(sys.argv[1]); lock.acquire(); print('ready', flush=True); sys.stdin.read()"
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "TMPDIR": str(tmp_path)}
    child = subprocess.Popen(
        [sys.executable, "-c", code, str(database)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        text=True,
    )
    lock = DatabaseProcessLock(database)
    try:
        assert child.stdout.readline().strip() == "ready"
        with pytest.raises(DomainError) as exc:
            lock.acquire()
        assert exc.value.code.value == "E_STORAGE_LOCKED"
        child.terminate()
        child.wait(timeout=10)
        lock.acquire()
    finally:
        lock.release()
        if child.poll() is None:
            child.kill()
            child.wait(timeout=10)
        child.stdin.close()
        child.stdout.close()
        child.stderr.close()


def test_export_delete_removes_row_and_artifacts_and_preserves_world(client):
    installed = client.post("/api/v1/samples/gray-harbor/install").json()
    exported = client.post(
        "/api/v1/exports", json={"kind": "module", "world_id": installed["world_id"], "format": "json"}
    )
    assert exported.status_code == 201, exported.text
    export_id = exported.json()["id"]
    directory = client.container.artifacts.root / export_id
    assert directory.exists()
    response = client.delete(f"/api/v1/exports/{export_id}")
    assert response.status_code == 204
    assert not directory.exists()
    assert client.get(f"/api/v1/exports/{export_id}").status_code == 404
    assert client.delete(f"/api/v1/exports/{export_id}").status_code == 404
    assert client.get(f"/api/v1/worlds/{installed['world_id']}").status_code == 200


def test_export_delete_denies_roles_and_active_jobs(client, monkeypatch):
    installed = client.post("/api/v1/samples/gray-harbor/install").json()
    monkeypatch.setattr("fireside_server.routers.transfer._submit_render", lambda *args: None)
    response = client.post(
        "/api/v1/exports", json={"kind": "module", "world_id": installed["world_id"], "format": "pdf"}
    )
    assert response.status_code == 202
    export_id = response.json()["id"]
    assert client.delete(f"/api/v1/exports/{export_id}").status_code == 409
    seats = client.get(f"/api/v1/channels/{installed['channel_id']}/seats").json()
    role = next(seat for seat in seats if seat["entity_id"])
    assert client.delete(f"/api/v1/exports/{export_id}", params={"as_seat": role["id"]}).status_code == 403
