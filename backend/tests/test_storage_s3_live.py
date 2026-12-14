"""Live S3 round trip against a real endpoint (MinIO in CI/local verification).

Skipped unless FIRESIDE_TEST_S3_ENDPOINT names a reachable S3 endpoint. Credentials come from
FIRESIDE_TEST_S3_ACCESS_KEY / FIRESIDE_TEST_S3_SECRET_KEY (throwaway values only). The test creates its own
bucket, exercises upload, dedupe, public rendition delivery, owner-only originals, backfill and GC against it,
and removes the bucket afterwards.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
from types import SimpleNamespace
from uuid import uuid4

import boto3
import httpx
import pytest
from botocore.config import Config as BotoConfig
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient
from PIL import Image

from fireside_bootstrap.blob_migration import migrate_blobs_to_s3
from fireside_bootstrap.config import load_settings
from fireside_files.blobs import LocalFsBlobStore
from fireside_files.blobs_s3 import S3BlobStore
from fireside_media.service.gc import MediaGcService
from fireside_server.app import create_app

pytestmark = pytest.mark.skipif(
    not os.environ.get("FIRESIDE_TEST_S3_ENDPOINT"), reason="FIRESIDE_TEST_S3_ENDPOINT not set; live S3 test skipped"
)

API = "/api/v1"
OWNER = {"Authorization": "Bearer live-test-token"}


def png(size=(480, 320), color=(120, 90, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture(scope="module")
def live(tmp_path_factory):
    endpoint = os.environ["FIRESIDE_TEST_S3_ENDPOINT"].rstrip("/")
    access = os.environ.get("FIRESIDE_TEST_S3_ACCESS_KEY", "minioadmin")
    secret = os.environ.get("FIRESIDE_TEST_S3_SECRET_KEY", "minioadmin")
    bucket = f"fireside-live-{uuid4().hex[:12]}"
    s3 = boto3.Session().client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=access,
        aws_secret_access_key=secret,
        region_name="us-east-1",
        config=BotoConfig(signature_version="s3v4", s3={"addressing_style": "path"}),
    )
    s3.create_bucket(Bucket=bucket)
    # Only renditions are public; originals stay owner-only behind the backend.
    s3.put_bucket_policy(
        Bucket=bucket,
        Policy=json.dumps(
            {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Effect": "Allow",
                        "Principal": "*",
                        "Action": "s3:GetObject",
                        "Resource": f"arn:aws:s3:::{bucket}/derived/*",
                    }
                ],
            }
        ),
    )
    home = tmp_path_factory.mktemp("s3-live")
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv("FIRESIDE_CONFIG", raising=False)
        mp.setenv("FIRESIDE_TOKEN", "live-test-token")
        cfg = load_settings(
            [],
            home=home,
            overrides={
                "model": "test",
                "server": {"realtime": {"heartbeat_s": 0.2}},
                "storage": {
                    "backend": "s3",
                    "s3": {
                        "bucket": bucket,
                        "endpoint_url": endpoint,
                        "access_key_id": access,
                        "secret_access_key": secret,
                        "force_path_style": True,
                        "public_base_url": f"{endpoint}/{bucket}",
                    },
                },
            },
        )
        with TestClient(create_app(cfg), base_url="http://localhost") as client:
            client.container = client.app.state.container
            yield SimpleNamespace(client=client, bucket=bucket, s3=s3, home=home, public_base=f"{endpoint}/{bucket}")
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket):
        objects = [{"Key": item["Key"]} for item in page.get("Contents", [])]
        if objects:
            s3.delete_objects(Bucket=bucket, Delete={"Objects": objects, "Quiet": True})
    s3.delete_bucket(Bucket=bucket)


def upload(live, data: bytes, name="live.png"):
    response = live.client.post(f"{API}/media", files={"file": (name, data, "image/png")}, headers=OWNER)
    assert response.status_code in (200, 201), response.text
    return response.json()


def object_key(key: str) -> str:
    return f"sha256/{key[:2]}/{key[2:4]}/{key}"


def test_upload_lands_in_the_bucket_under_its_digest(live):
    data = png()
    asset = upload(live, data)
    key = asset["key"]
    assert key == hashlib.sha256(data).hexdigest()
    head = live.s3.head_object(Bucket=live.bucket, Key=object_key(key))
    assert head["ContentLength"] == len(data)
    assert head["ContentType"] == "image/png"
    body = live.s3.get_object(Bucket=live.bucket, Key=object_key(key))["Body"].read()
    assert hashlib.sha256(body).hexdigest() == key
    # The same bytes upload once.
    again = upload(live, data, name="copy.png")
    assert again["key"] == key and again["created"] is False


def test_rendition_redirects_to_the_public_bucket_and_serves_anonymously(live):
    key = upload(live, png(color=(200, 10, 10)))["key"]
    response = live.client.get(f"{API}/media/img/{key}/thumb.webp", follow_redirects=False)
    assert response.status_code == 302, response.text
    location = response.headers["location"]
    assert location == f"{live.public_base}/derived/{key}/thumb"
    assert response.headers["cache-control"] == "public, max-age=31536000, immutable"
    fetched = httpx.get(location, timeout=15)
    assert fetched.status_code == 200, fetched.text
    assert fetched.headers["content-type"] == "image/webp"
    with Image.open(io.BytesIO(fetched.content)) as out:
        assert out.format == "WEBP" and max(out.size) == 256
    # The original is not public: only renditions carry the allow policy.
    original = httpx.get(f"{live.public_base}/{object_key(key)}", timeout=15)
    assert original.status_code == 403


def test_owner_content_streams_the_original_through_the_backend(live):
    data = png(color=(10, 200, 10))
    asset = upload(live, data)
    assert live.client.get(f"{API}/media/{asset['id']}/content").status_code == 401
    response = live.client.get(f"{API}/media/{asset['id']}/content", headers=OWNER)
    assert response.status_code == 200
    assert response.content == data


async def test_backfill_copies_local_blobs_then_the_bucket_serves_alone(live):
    local = LocalFsBlobStore(live.home / "blobs")
    data = png(color=(70, 70, 200))
    info = local.put(data, mime="image/png")
    local.put_derived(info.ref, "thumb", b"live-webp", "image/webp")
    report = await migrate_blobs_to_s3(live.client.container)
    assert report.ok and report.copied == 1 and report.derived_copied == 1
    again = await migrate_blobs_to_s3(live.client.container)
    assert again.ok and again.skipped == 1 and again.derived_skipped == 1
    # A store without the local fallback reads the backfilled ref from the bucket alone.
    cfg = live.client.container.config
    alone = S3BlobStore(
        bucket=cfg.storage.s3.bucket,
        endpoint_url=cfg.storage.s3.endpoint_url,
        access_key_id=cfg.storage.s3.access_key_id,
        secret_access_key=cfg.storage.s3.secret_access_key,
        force_path_style=True,
    )
    assert alone.read(info.ref) == data
    assert alone.open_derived(info.ref, "thumb") == b"live-webp"
    local.delete(info.ref)
    assert live.client.container.blobs.read(info.ref) == data


async def test_gc_removes_orphans_from_the_bucket(live):
    doomed = upload(live, png(color=(1, 2, 3)))
    assert live.client.delete(f"{API}/media/{doomed['id']}?purge=true", headers=OWNER).status_code == 204
    gc = await live.client.container.load(MediaGcService)
    report = await gc.gc_blobs(dry_run=False)
    assert report.orphans >= 1
    with pytest.raises(ClientError):
        live.s3.head_object(Bucket=live.bucket, Key=object_key(doomed["key"]))


def test_doctor_reports_the_s3_backend(live):
    checks = {c["name"]: c for c in live.client.get(f"{API}/doctor", headers=OWNER).json()["checks"]}
    assert checks["storage"]["ok"] is True
    assert f"s3 bucket={live.bucket}" in checks["storage"]["detail"]
    assert checks["blobs_missing"]["ok"] is True
