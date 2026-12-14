"""The S3-compatible blob store's wire contract: keys, checksums, dedupe, errors and fallback reads."""

from __future__ import annotations

import base64
import hashlib
import io

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError
from botocore.response import StreamingBody
from botocore.stub import Stubber
from fireside_kernel.blobs import BlobInfo
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.redaction import MASK, Redactor

from fireside_files.blobs import LocalFsBlobStore
from fireside_files.blobs_s3 import S3BlobStore, backfill_local_to_s3

BUCKET = "fireside-test"
DATA = b"\x89PNG\r\n\x1a\n" + bytes(32)
REF = hashlib.sha256(DATA).hexdigest()
KEY = f"sha256/{REF[:2]}/{REF[2:4]}/{REF}"
MD5 = base64.b64encode(hashlib.md5(DATA, usedforsecurity=False).digest()).decode()


def make_store(**kw) -> S3BlobStore:
    defaults = {
        "bucket": BUCKET,
        "endpoint_url": "http://127.0.0.1:9000",
        "access_key_id": "test-key",
        "secret_access_key": "test-secret",
        "force_path_style": True,
    }
    return S3BlobStore(**(defaults | kw))


def body(data: bytes) -> StreamingBody:
    return StreamingBody(io.BytesIO(data), len(data))


def test_put_uploads_the_digest_key_with_checksum_and_verifies_the_size():
    store = make_store()
    with Stubber(store._client) as stub:
        stub.add_client_error("head_object", "404", http_status_code=404)
        stub.add_response(
            "put_object",
            {"ETag": '"etag"'},
            {"Bucket": BUCKET, "Key": KEY, "Body": DATA, "ContentType": "image/png", "ContentMD5": MD5},
        )
        stub.add_response("head_object", {"ContentLength": len(DATA)})
        info = store.put(DATA, mime="image/png")
    assert info == BlobInfo(ref=REF, size_bytes=len(DATA), mime="image/png")


def test_put_skips_the_upload_when_the_object_already_holds_the_content():
    store = make_store()
    with Stubber(store._client) as stub:
        stub.add_response("head_object", {"ContentLength": len(DATA)})
        info = store.put(io.BytesIO(DATA), mime="image/png")
    assert info.ref == REF


def test_put_refuses_a_round_trip_whose_size_does_not_match():
    store = make_store()
    with Stubber(store._client) as stub:
        stub.add_client_error("head_object", "404", http_status_code=404)
        stub.add_response("put_object", {"ETag": '"etag"'})
        stub.add_response("head_object", {"ContentLength": len(DATA) - 1})
        with pytest.raises(DomainError) as exc:
            store.put(DATA, mime="image/png")
    assert exc.value.code is ErrorCode.E_INTERNAL
    assert exc.value.details["reason"] == "size_mismatch"


def test_read_and_open_return_the_stored_bytes():
    store = make_store()
    with Stubber(store._client) as stub:
        stub.add_response("get_object", {"Body": body(DATA), "ContentLength": len(DATA)})
        assert store.read(REF) == DATA
    with Stubber(store._client) as stub:
        stub.add_response("get_object", {"Body": body(DATA), "ContentLength": len(DATA)})
        assert store.open(REF).read() == DATA


def test_a_missing_blob_is_the_media_content_error():
    store = make_store()
    for method, code in (("get_object", "NoSuchKey"), ("head_object", "404")):
        with Stubber(store._client) as stub:
            stub.add_client_error(method, code, http_status_code=404)
            if method == "get_object":
                with pytest.raises(DomainError) as exc:
                    store.read(REF)
            else:
                assert store.exists(REF) is False
                continue
        assert exc.value.code is ErrorCode.E_MEDIA_CONTENT_MISSING


def test_stat_heads_the_size_and_sniffs_the_leading_bytes():
    store = make_store()
    with Stubber(store._client) as stub:
        stub.add_response("head_object", {"ContentLength": len(DATA)})
        stub.add_response(
            "get_object",
            {"Body": body(DATA[:16]), "ContentLength": 16},
            {"Bucket": BUCKET, "Key": KEY, "Range": "bytes=0-15"},
        )
        info = store.stat(REF)
    assert (info.size_bytes, info.mime) == (len(DATA), "image/png")


def test_a_server_error_is_internal_and_a_transport_failure_is_unreachable():
    store = make_store()
    with Stubber(store._client) as stub:
        stub.add_client_error("head_object", "AccessDenied", http_status_code=403)
        with pytest.raises(DomainError) as exc:
            store.exists(REF)
    assert exc.value.code is ErrorCode.E_INTERNAL
    assert exc.value.details["reason"] == "s3_error"

    def unreachable(**_kw):
        raise EndpointConnectionError(endpoint_url="http://127.0.0.1:9000")

    store._client.head_object = unreachable
    with pytest.raises(DomainError) as exc:
        store.exists(REF)
    assert exc.value.details["reason"] == "s3_unreachable"


def test_derived_renditions_live_under_their_own_prefix():
    store = make_store(prefix="fireside")
    derived_key = f"fireside/derived/{REF}/thumb"
    webp = b"RIFFxxxxWEBP"
    with Stubber(store._client) as stub:
        stub.add_response(
            "put_object",
            {"ETag": '"etag"'},
            {
                "Bucket": BUCKET,
                "Key": derived_key,
                "Body": webp,
                "ContentType": "image/webp",
                "ContentMD5": base64.b64encode(hashlib.md5(webp, usedforsecurity=False).digest()).decode(),
            },
        )
        store.put_derived(REF, "thumb", webp, "image/webp")
    with Stubber(store._client) as stub:
        stub.add_response("get_object", {"Body": body(webp), "ContentLength": len(webp)})
        assert store.open_derived(REF, "thumb") == webp
    with Stubber(store._client) as stub:
        stub.add_response(
            "list_objects_v2",
            {"Contents": [{"Key": derived_key}], "IsTruncated": False},
            {"Bucket": BUCKET, "Prefix": "fireside/derived/"},
        )
        stub.add_response(
            "delete_objects",
            {"Deleted": [{"Key": derived_key}]},
            {"Bucket": BUCKET, "Delete": {"Objects": [{"Key": derived_key}], "Quiet": True}},
        )
        store.clear_derived()


def test_delete_removes_the_original_and_every_derived_variant():
    store = make_store()
    with Stubber(store._client) as stub:
        stub.add_response("delete_object", {}, {"Bucket": BUCKET, "Key": KEY})
        stub.add_response(
            "list_objects_v2",
            {"Contents": [{"Key": f"derived/{REF}/thumb"}, {"Key": f"derived/{REF}/medium"}], "IsTruncated": False},
            {"Bucket": BUCKET, "Prefix": f"derived/{REF}/"},
        )
        stub.add_response("delete_objects", {"Deleted": []})
        store.delete(REF)


def test_iter_refs_pages_the_original_prefix_and_keeps_only_digests():
    store = make_store()
    other = "b" * 64
    with Stubber(store._client) as stub:
        stub.add_response(
            "list_objects_v2",
            {
                "Contents": [{"Key": f"sha256/{REF[:2]}/{REF[2:4]}/{REF}"}, {"Key": "sha256/xx/not-a-digest"}],
                "IsTruncated": True,
                "NextContinuationToken": "t",
            },
            {"Bucket": BUCKET, "Prefix": "sha256/"},
        )
        stub.add_response(
            "list_objects_v2",
            {"Contents": [{"Key": f"sha256/{other[:2]}/{other[2:4]}/{other}"}], "IsTruncated": False},
            {"Bucket": BUCKET, "Prefix": "sha256/", "ContinuationToken": "t"},
        )
        assert list(store.iter_refs()) == sorted([REF, other])


def test_reads_fall_back_to_the_local_store_while_the_bucket_is_empty(tmp_path):
    local = LocalFsBlobStore(tmp_path)
    local.put(DATA, mime="image/png")
    local.put_derived(REF, "thumb", b"webp", "image/webp")
    store = make_store(fallback=local)
    with Stubber(store._client) as stub:
        stub.add_client_error("get_object", "NoSuchKey", http_status_code=404)
        assert store.read(REF) == DATA
    with Stubber(store._client) as stub:
        stub.add_client_error("head_object", "404", http_status_code=404)
        assert store.exists(REF)
    with Stubber(store._client) as stub:
        stub.add_client_error("get_object", "NoSuchKey", http_status_code=404)
        assert store.open_derived(REF, "thumb") == b"webp"
    assert store.local_path(REF) == local.local_path(REF)
    # Writes still go to the bucket even while reads fall back.
    with Stubber(store._client) as stub:
        stub.add_client_error("head_object", "404", http_status_code=404)
        stub.add_response("put_object", {"ETag": '"etag"'})
        stub.add_response("head_object", {"ContentLength": len(DATA)})
        assert store.put(DATA, mime="image/png").ref == REF


def test_without_a_fallback_a_missing_object_stays_missing(tmp_path):
    store = make_store()
    assert store.local_path(REF) is None
    with Stubber(store._client) as stub:
        stub.add_client_error("get_object", "NoSuchKey", http_status_code=404)
        with pytest.raises(DomainError) as exc:
            store.read(REF)
    assert exc.value.code is ErrorCode.E_MEDIA_CONTENT_MISSING


def test_public_urls_need_a_configured_base():
    assert make_store().public_url(REF, "thumb") is None
    store = make_store(prefix="fireside/", public_base_url="https://cdn.example.com/")
    assert store.public_url(REF, "thumb") == f"https://cdn.example.com/fireside/derived/{REF}/thumb"


def test_credentials_are_registered_for_redaction():
    make_store(access_key_id="AKIA-example-key", secret_access_key="secret-value-123")
    assert Redactor.redact("key=AKIA-example-key secret=secret-value-123") == f"key={MASK} secret={MASK}"


def test_backfill_copies_verifies_and_skips_present_objects(tmp_path):
    local = LocalFsBlobStore(tmp_path)
    local.put(DATA, mime="image/png")
    local.put(b"second blob", mime="text/plain")
    local.put_derived(REF, "thumb", b"webp-bytes", "image/webp")
    store = make_store()
    second = hashlib.sha256(b"second blob").hexdigest()
    second_key = f"sha256/{second[:2]}/{second[2:4]}/{second}"
    with Stubber(store._client) as stub:
        # First original: absent, uploaded, verified by a full round trip.
        stub.add_client_error("head_object", "404", http_status_code=404)
        stub.add_client_error("head_object", "404", http_status_code=404)
        stub.add_response("put_object", {"ETag": '"etag"'})
        stub.add_response("head_object", {"ContentLength": len(DATA)})
        stub.add_response("get_object", {"Body": body(DATA), "ContentLength": len(DATA)})
        # Second original: already present with the same size, skipped.
        stub.add_response("head_object", {"ContentLength": len(b"second blob")})
        # Derived rendition: absent, uploaded, verified byte for byte.
        stub.add_client_error("head_object", "404", http_status_code=404)
        stub.add_response("put_object", {"ETag": '"etag"'})
        stub.add_response("get_object", {"Body": body(b"webp-bytes"), "ContentLength": 9})
        report = backfill_local_to_s3(local, store)
    assert report.ok
    assert (report.scanned, report.copied, report.skipped) == (2, 1, 1)
    assert report.bytes_copied == len(DATA)
    assert (report.derived_copied, report.derived_skipped) == (1, 0)


def test_backfill_reports_a_corrupt_source_without_stopping(tmp_path):
    local = LocalFsBlobStore(tmp_path)
    info = local.put(DATA, mime="image/png")
    path = local.local_path(info.ref)
    assert path is not None
    path.write_bytes(b"tampered")  # The stored bytes no longer hash to their key.
    store = make_store()
    report = backfill_local_to_s3(local, store)
    assert not report.ok
    assert report.copied == 0
    assert report.failures == ((info.ref, "source digest mismatch"),)


def test_client_error_details_never_carry_credentials():
    store = make_store(secret_access_key="secret-value-123")
    with Stubber(store._client) as stub:
        stub.add_client_error("head_object", "AccessDenied", http_status_code=403)
        with pytest.raises(DomainError) as exc:
            store.exists(REF)
    assert "secret-value-123" not in str(exc.value.details)
    assert exc.value.details == {"reason": "s3_error", "action": "head"}


def test_client_error_type_is_not_swallowed_as_missing():
    store = make_store()
    with Stubber(store._client) as stub:
        stub.add_client_error("get_object", "SlowDown", http_status_code=503)
        with pytest.raises(DomainError) as exc:
            store.read(REF)
    assert exc.value.code is ErrorCode.E_INTERNAL
    assert isinstance(exc.value.__cause__, ClientError)
