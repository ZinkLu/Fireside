"""Backup restoration and workspace process locking."""

import hashlib
import io
import json
import os
import subprocess
import sys
import zipfile

import pytest
from fireside_kernel.errors import DomainError
from fireside.media.service.assets import MediaAssetService
from fireside.bootstrap.container import Container
from fireside.bootstrap.config import load_settings
from fireside.samples.service.installs import SampleService
from fireside.store.database import Database
from fireside.store.orm.transaction import transaction_scope
from fireside.store.orm.session import close_current_session
from fireside.store.process_lock import DatabaseProcessLock
from fireside.store.workspace_backup import WorkspaceBackup
from PIL import Image

SAMPLE = "spring-pavilion"
SETTINGS = {"model": "test"}


@pytest.fixture
async def saved_workspace(tmp_path):
    c = Container(load_settings([], home=tmp_path / "source", overrides=SETTINGS))
    await c.start()
    try:
        installed = await (await c.load(SampleService)).install(SAMPLE)
        module = await c.repos.modules.get(installed.module_id)
        image = io.BytesIO()
        Image.new("RGB", (6, 7)).save(image, format="PNG")
        async with transaction_scope():
            asset = (
                await (await c.load(MediaAssetService)).upload_asset(
                    world_id=module.world_id,
                    data=image.getvalue(),
                    filename="backup.png",
                    declared_mime="image/png",
                )
            ).asset
        workspace = WorkspaceBackup(db=c.db, blobs=c.blobs.root)
        yield workspace, await workspace.backup(tmp_path / "saved.zip"), installed, asset
    finally:
        await close_current_session()
        await c.shutdown()


async def test_round_trip_restores_modules_and_blobs(saved_workspace, tmp_path):
    source, archive, installed, asset = saved_workspace
    home = tmp_path / "target"
    db = Database(home / "fireside.db")
    await db.migrate()
    target = WorkspaceBackup(db=db, blobs=home / "blobs")
    lock = DatabaseProcessLock(db.path)
    lock.acquire()
    try:
        before = home / "backups" / "before.zip"
        await target.restore(archive, before_backup=before)
        assert before.is_file()
    finally:
        lock.release()
    loaded = Container(load_settings([], home=home, overrides=SETTINGS))
    await loaded.start()
    try:
        assert await loaded.repos.modules.get(installed.module_id) is not None
        restored = await loaded.repos.media_assets.get(asset.id)
        original = source.blobs.joinpath("sha256", asset.blob_ref[:2], asset.blob_ref[2:4], asset.blob_ref)
        assert loaded.blobs.read(restored.blob_ref) == original.read_bytes()
    finally:
        await close_current_session()
        await loaded.shutdown()


@pytest.mark.parametrize("damage", ["hash", "version", "missing-blob", "database", "traversal"])
async def test_bad_package_changes_no_target_files(saved_workspace, tmp_path, damage):
    _source, archive, _installed, _asset = saved_workspace
    home = tmp_path / "target"
    db = Database(home / "fireside.db")
    await db.migrate()
    target = WorkspaceBackup(db=db, blobs=home / "blobs")
    target.blobs.mkdir(parents=True)
    marker = target.blobs / "keep.txt"
    marker.write_text("keep target bytes")
    before_db = db.path.read_bytes()
    with zipfile.ZipFile(archive) as source_zip:
        payloads = {name: source_zip.read(name) for name in source_zip.namelist()}
    manifest = json.loads(payloads["manifest.json"])
    blob_name = next(name for name in payloads if name.startswith("blobs/"))
    if damage == "hash":
        payloads[blob_name] = b"tampered payload"
    elif damage == "version":
        manifest["version"] = 99
    elif damage == "missing-blob":
        payloads.pop(blob_name)
        manifest["files"] = [item for item in manifest["files"] if item["path"] != blob_name]
    elif damage == "database":
        payloads["database/fireside.db"] = b"corrupt sqlite with valid outer manifest"
        row = next(item for item in manifest["files"] if item["path"] == "database/fireside.db")
        row.update(size=len(payloads[row["path"]]), sha256=hashlib.sha256(payloads[row["path"]]).hexdigest())
    else:
        payloads["blobs/../escape.txt"] = b"escape"
        manifest["files"].append(
            {"path": "blobs/../escape.txt", "size": 6, "sha256": hashlib.sha256(b"escape").hexdigest()}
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
    shared = tmp_path / "shared"
    overrides = {
        **SETTINGS,
        "storage": {"db_path": str(shared / "db.sqlite"), "blobs_dir": str(shared / "blobs")},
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
    code = (
        "from fireside.store.process_lock import DatabaseProcessLock; import sys;"
        "lock=DatabaseProcessLock(sys.argv[1]); lock.acquire(); print('ready', flush=True); sys.stdin.read()"
    )
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "TMPDIR": str(tmp_path)}
    child = subprocess.Popen(  # noqa: S603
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
