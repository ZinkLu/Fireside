"""S3-compatible storage end to end offline: config wiring, uploads, rendition delivery, backfill and GC.

The bucket is an in-memory S3 double (tests.support.s3) speaking the same keys, checksums and errors, so these
tests cover the whole seam without a network; the live MinIO round trip lives in test_storage_s3_live.py.
"""

from __future__ import annotations

import hashlib
import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from fireside_bootstrap.blob_migration import migrate_blobs_to_s3
from fireside_bootstrap.config import load_settings
from fireside_bootstrap.container import Container
from fireside_files.blobs import LocalFsBlobStore
from fireside_files.blobs_s3 import S3BlobStore
from fireside_server.app import create_app
from tests.support.s3 import FakeS3Client

API = "/api/v1"
IMMUTABLE = "public, max-age=31536000, immutable"
_TEST_SETTINGS = {"model": "test", "server": {"realtime": {"heartbeat_s": 0.2}}}
_S3 = {"bucket": "fireside-test", "endpoint_url": "http://127.0.0.1:9000", "force_path_style": True}
OWNER = {"Authorization": "Bearer 123456"}


def png(size=(320, 240), color=(180, 60, 60)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def settings(tmp_path, **s3kw):
    return load_settings([], home=tmp_path, overrides=_TEST_SETTINGS | {"storage": {"backend": "s3", "s3": _S3 | s3kw}})


@pytest.fixture()
def fake_bucket(monkeypatch):
    """Every S3 client the container builds speaks to one in-memory bucket."""
    fake = FakeS3Client()

    class _Session:
        def client(self, name, **_kw):
            assert name == "s3"
            return fake

    monkeypatch.setattr("fireside_files.blobs_s3.boto3.Session", _Session)
    return fake


@pytest.fixture()
def s3_public(tmp_path, monkeypatch, fake_bucket):
    monkeypatch.delenv("FIRESIDE_CONFIG", raising=False)
    monkeypatch.setenv("FIRESIDE_TOKEN", "123456")
    cfg = settings(tmp_path, public_base_url="https://cdn.example.com")
    with TestClient(create_app(cfg), base_url="http://localhost") as c:
        c.container = c.app.state.container
        yield c


@pytest.fixture()
def s3_private(tmp_path, monkeypatch, fake_bucket):
    monkeypatch.delenv("FIRESIDE_CONFIG", raising=False)
    monkeypatch.setenv("FIRESIDE_TOKEN", "123456")
    cfg = settings(tmp_path)
    with TestClient(create_app(cfg), base_url="http://localhost") as c:
        c.container = c.app.state.container
        yield c


def upload(client, data: bytes, name="portrait.png"):
    response = client.post(f"{API}/media", files={"file": (name, data, "image/png")}, headers=OWNER)
    assert response.status_code in (200, 201), response.text
    return response.json()


def image_url(key: str, variant: str) -> str:
    return f"{API}/media/img/{key}/{variant}.webp"


def test_the_container_builds_one_s3_store_with_an_optional_local_fallback(tmp_path, fake_bucket):
    c = Container(settings(tmp_path))
    assert isinstance(c.blobs, S3BlobStore)
    assert isinstance(c.blobs.fallback, LocalFsBlobStore)
    retired = Container(settings(tmp_path, fallback_local=False))
    assert isinstance(retired.blobs, S3BlobStore)
    assert retired.blobs.fallback is None


def test_credentials_can_come_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("FIRESIDE_STORAGE__S3__ACCESS_KEY_ID", "env-access-key")
    monkeypatch.setenv("FIRESIDE_STORAGE__S3__SECRET_ACCESS_KEY", "env-secret-value")
    cfg = settings(tmp_path)
    assert cfg.storage.s3.access_key_id == "env-access-key"
    assert cfg.storage.s3.secret_access_key == "env-secret-value"


def test_uploads_store_the_original_under_its_digest_key(s3_public, fake_bucket):
    data = png()
    asset = upload(s3_public, data)
    key = asset["key"]
    assert key == hashlib.sha256(data).hexdigest()
    object_key = f"sha256/{key[:2]}/{key[2:4]}/{key}"
    assert fake_bucket.objects[object_key] == (data, "image/png")


def test_identical_uploads_keep_one_object(s3_public, fake_bucket):
    data = png()
    first = upload(s3_public, data)
    second = upload(s3_public, data, name="copy.png")
    assert first["key"] == second["key"]
    assert len(fake_bucket.puts) == 1


def test_renditions_redirect_to_the_public_base_once_materialized(s3_public, fake_bucket):
    key = upload(s3_public, png())["key"]
    url = image_url(key, "thumb")
    response = s3_public.get(url, follow_redirects=False)
    assert response.status_code == 302, response.text
    assert response.headers["location"] == f"https://cdn.example.com/derived/{key}/thumb"
    assert response.headers["cache-control"] == IMMUTABLE
    assert response.headers["etag"] == f'"{key}:thumb"'
    assert response.headers["x-content-type-options"] == "nosniff"
    stored, mime = fake_bucket.objects[f"derived/{key}/thumb"]
    assert mime == "image/webp" and stored[8:12] == b"WEBP"
    puts = len(fake_bucket.puts)
    again = s3_public.get(url, follow_redirects=False)
    assert again.status_code == 302
    assert len(fake_bucket.puts) == puts  # The second request redirects without touching the bucket.


def test_renditions_without_a_public_base_are_served_from_the_bucket(s3_private, fake_bucket):
    key = upload(s3_private, png())["key"]
    response = s3_private.get(image_url(key, "medium"))
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "image/webp"
    assert response.headers["cache-control"] == IMMUTABLE
    with Image.open(io.BytesIO(response.content)) as out:
        assert out.format == "WEBP" and max(out.size) == 320  # Renditions never upscale.
    assert f"derived/{key}/medium" in fake_bucket.objects


def test_conditional_requests_answer_304_before_any_redirect(s3_public, fake_bucket):
    key = upload(s3_public, png())["key"]
    response = s3_public.get(image_url(key, "thumb"), headers={"If-None-Match": f'"{key}:thumb"'})
    assert response.status_code == 304
    assert response.content == b""


def test_owner_content_reads_the_original_through_the_bucket(s3_public, fake_bucket):
    data = png()
    asset = upload(s3_public, data)
    assert s3_public.get(f"{API}/media/{asset['id']}/content").status_code == 401
    response = s3_public.get(f"{API}/media/{asset['id']}/content", headers=OWNER)
    assert response.status_code == 200
    assert response.content == data


async def test_gc_deletes_purged_orphans_from_the_bucket_and_keeps_live_blobs(s3_public, fake_bucket):
    from fireside_media.service.gc import MediaGcService

    doomed = upload(s3_public, png(color=(10, 20, 30)))
    kept = upload(s3_public, png(color=(40, 50, 60)))
    assert s3_public.delete(f"{API}/media/{doomed['id']}?purge=true", headers=OWNER).status_code == 204
    gc = await s3_public.container.load(MediaGcService)
    report = await gc.gc_blobs(dry_run=False)
    assert report.orphans == 1
    assert f"sha256/{doomed['key'][:2]}/{doomed['key'][2:4]}/{doomed['key']}" not in fake_bucket.objects
    assert f"sha256/{kept['key'][:2]}/{kept['key'][2:4]}/{kept['key']}" in fake_bucket.objects


async def test_backfill_copies_local_blobs_and_is_idempotent(tmp_path, fake_bucket):
    local = LocalFsBlobStore(tmp_path / "blobs")
    data = png()
    info = local.put(data, mime="image/png")
    local.put_derived(info.ref, "thumb", b"webp-bytes", "image/webp")
    c = Container(settings(tmp_path))
    await c.start()
    try:
        # Before the backfill the fallback keeps every ref readable.
        assert c.blobs.read(info.ref) == data
        report = await migrate_blobs_to_s3(c)
        assert report.ok and (report.scanned, report.copied, report.skipped) == (1, 1, 0)
        assert (report.derived_copied, report.derived_skipped) == (1, 0)
        again = await migrate_blobs_to_s3(c)
        assert again.ok and (again.copied, again.skipped) == (0, 1)
        assert (again.derived_copied, again.derived_skipped) == (0, 1)
        # With the local copy retired the bucket alone serves the ref.
        local.delete(info.ref)
        assert c.blobs.read(info.ref) == data
        assert c.blobs.open_derived(info.ref, "thumb") == b"webp-bytes"
    finally:
        await c.shutdown()


def test_doctor_names_the_storage_backend(s3_public):
    checks = {c["name"]: c for c in s3_public.get(f"{API}/doctor", headers=OWNER).json()["checks"]}
    assert checks["storage"]["ok"] is True
    assert "s3 bucket=fireside-test" in checks["storage"]["detail"]
    assert checks["blobs_missing"]["ok"] is True
    assert checks["blobs_integrity"]["ok"] is True
