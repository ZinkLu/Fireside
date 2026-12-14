"""Content-addressed media files in S3-compatible object storage.

The key layout mirrors the local store's persisted layout: originals under ``sha256/<aa>/<bb>/<digest>`` and
renditions under ``derived/<digest>/<variant>``, optionally under a configured prefix. One atomic PUT per object;
the digest is computed from the payload before the upload and ``ContentMD5`` lets the server verify the transfer.
"""

from __future__ import annotations

import base64
import hashlib
import io
import logging
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, TypedDict

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError
from fireside_kernel.blobs import BlobInfo, BlobRef
from fireside_kernel.errors import DomainError, ErrorCode, ValidationError
from fireside_kernel.redaction import Redactor

from fireside_files.blobs import _HEX64, _VARIANT, LocalFsBlobStore, _check_ref, _sniff

logger = logging.getLogger(__name__)

_CHUNK = 1024 * 1024
_MISSING_CODES = {"404", "NoSuchKey"}


class _ObjectHead(TypedDict, total=False):
    ContentLength: int
    ContentType: str


def _error_code(exc: ClientError, default: str) -> str:
    error = exc.response.get("Error")
    if isinstance(error, dict):
        return error.get("Code", default)
    return default


def _is_missing(exc: ClientError) -> bool:
    return _error_code(exc, "") in _MISSING_CODES


def _client_error(action: str, exc: ClientError) -> DomainError:
    code = _error_code(exc, "unknown")
    logger.warning("s3 %s failed: %s", action, code)
    return DomainError(ErrorCode.E_INTERNAL, "Object storage request failed", {"reason": "s3_error", "action": action})


def _transport_error(action: str, exc: BotoCoreError) -> DomainError:
    logger.warning("s3 %s unreachable: %s", action, type(exc).__name__)
    return DomainError(
        ErrorCode.E_INTERNAL, "Object storage unreachable", {"reason": "s3_unreachable", "action": action}
    )


class S3BlobStore:
    """A ``BlobStore`` over any S3-compatible endpoint: AWS S3, Cloudflare R2, MinIO and alike.

    Writes always go to the bucket. While a local fallback is configured, reads that miss the bucket fall back to
    the local store, so a workspace can switch backends before its blobs are backfilled without breaking a ref.
    """

    def __init__(
        self,
        *,
        bucket: str,
        endpoint_url: str | None = None,
        region: str = "us-east-1",
        prefix: str = "",
        access_key_id: str | None = None,
        secret_access_key: str | None = None,
        force_path_style: bool = False,
        public_base_url: str | None = None,
        fallback: LocalFsBlobStore | None = None,
    ) -> None:
        if not bucket:
            raise ValidationError("Object storage bucket is required", {"bucket": bucket})
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        if self.prefix:
            self.prefix += "/"
        self.public_base_url = public_base_url.rstrip("/") if public_base_url else None
        self.fallback = fallback
        Redactor.register(access_key_id)
        Redactor.register(secret_access_key)
        # ContentMD5 is sent explicitly on every write; the SDK's default checksum negotiation stays off so the
        # same request shape works against AWS, R2 and MinIO alike.
        config = BotoConfig(
            signature_version="s3v4",
            s3={"addressing_style": "path" if force_path_style else "auto"},
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            retries={"max_attempts": 3, "mode": "standard"},
            connect_timeout=5,
            read_timeout=120,
        )
        self._client = boto3.Session().client(
            "s3",
            endpoint_url=endpoint_url,
            region_name=region,
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
            config=config,
        )
        logger.info(
            "S3BlobStore ready bucket=%s endpoint=%s prefix=%r fallback=%s",
            bucket,
            endpoint_url or "aws",
            self.prefix,
            fallback is not None,
        )

    # ------------------------------------------------------------ keys
    def _key(self, ref: str) -> str:
        ref = _check_ref(ref)
        return f"{self.prefix}sha256/{ref[:2]}/{ref[2:4]}/{ref}"

    def _derived_key(self, ref: str, variant: str) -> str:
        ref = _check_ref(ref)
        if not _VARIANT.match(variant):
            raise ValidationError("Invalid media variant", {"variant": variant})
        return f"{self.prefix}derived/{ref}/{variant}"

    def _missing(self, ref: str) -> DomainError:
        logger.warning("blob missing %s", ref)
        return DomainError(ErrorCode.E_MEDIA_CONTENT_MISSING, "Media file missing", {"ref": ref})

    def _head(self, key: str) -> _ObjectHead | None:
        """Object metadata, or None when the object does not exist."""
        try:
            return self._client.head_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            if _is_missing(exc):
                return None
            raise _client_error("head", exc) from exc
        except BotoCoreError as exc:
            raise _transport_error("head", exc) from exc

    def _get(self, key: str, *, range_: str | None = None) -> bytes | None:
        kwargs: dict[str, str] = {"Bucket": self.bucket, "Key": key}
        if range_ is not None:
            kwargs["Range"] = range_
        try:
            response = self._client.get_object(**kwargs)
            return response["Body"].read()
        except ClientError as exc:
            if _is_missing(exc):
                return None
            raise _client_error("get", exc) from exc
        except BotoCoreError as exc:
            raise _transport_error("get", exc) from exc

    def _put(self, key: str, data: bytes, mime: str) -> None:
        try:
            self._client.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=data,
                ContentType=mime,
                ContentMD5=base64.b64encode(hashlib.md5(data, usedforsecurity=False).digest()).decode(),
            )
        except ClientError as exc:
            raise _client_error("put", exc) from exc
        except BotoCoreError as exc:
            raise _transport_error("put", exc) from exc

    def _delete_prefix(self, prefix: str) -> int:
        deleted = 0
        try:
            paginator = self._client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
                objects = [{"Key": item["Key"]} for item in page.get("Contents", [])]
                if not objects:
                    continue
                self._client.delete_objects(Bucket=self.bucket, Delete={"Objects": objects, "Quiet": True})
                deleted += len(objects)
        except ClientError as exc:
            raise _client_error("delete", exc) from exc
        except BotoCoreError as exc:
            raise _transport_error("delete", exc) from exc
        return deleted

    # ------------------------------------------------------------ BlobStore
    def put(self, data: bytes | BinaryIO, *, mime: str) -> BlobInfo:
        """Write content under its digest, skipping the upload when the object already holds it."""
        stream: BinaryIO = io.BytesIO(data) if isinstance(data, bytes | bytearray | memoryview) else data
        h = hashlib.sha256()
        buffer = io.BytesIO()
        size = 0
        while True:
            chunk = stream.read(_CHUNK)
            if not chunk:
                break
            h.update(chunk)
            buffer.write(chunk)
            size += len(chunk)
        ref = BlobRef(h.hexdigest())
        key = self._key(ref)
        head = self._head(key)
        if head is not None and head.get("ContentLength") == size:
            logger.debug("blob %s already present (%d bytes)", ref, size)
            return BlobInfo(ref=ref, size_bytes=size, mime=mime)
        payload = buffer.getvalue()
        self._put(key, payload, mime)
        stored = self._head(key)
        if stored is None or stored.get("ContentLength") != size:
            raise DomainError(
                ErrorCode.E_INTERNAL, "Failed to store media file", {"reason": "size_mismatch", "ref": ref}
            )
        logger.info("blob stored %s (%d bytes, %s)", ref, size, mime)
        return BlobInfo(ref=ref, size_bytes=size, mime=mime)

    def open(self, ref: BlobRef) -> BinaryIO:
        key = self._key(ref)
        try:
            response = self._client.get_object(Bucket=self.bucket, Key=key)
            return response["Body"]
        except ClientError as exc:
            if _is_missing(exc) and self.fallback is not None:
                return self.fallback.open(ref)
            if _is_missing(exc):
                raise self._missing(ref) from exc
            raise _client_error("get", exc) from exc
        except BotoCoreError as exc:
            raise _transport_error("get", exc) from exc

    def read(self, ref: BlobRef) -> bytes:
        data = self._get(self._key(ref))
        if data is not None:
            return data
        if self.fallback is not None:
            return self.fallback.read(ref)
        raise self._missing(ref)

    def exists(self, ref: BlobRef) -> bool:
        try:
            key = self._key(ref)
        except ValidationError:
            return False
        if self._head(key) is not None:
            return True
        return self.fallback.exists(ref) if self.fallback is not None else False

    def stat(self, ref: BlobRef) -> BlobInfo:
        key = self._key(ref)
        head = self._head(key)
        if head is None:
            if self.fallback is not None:
                return self.fallback.stat(ref)
            raise self._missing(ref)
        head_bytes = self._get(key, range_="bytes=0-15") if head.get("ContentLength", 0) else b""
        return BlobInfo(ref=ref, size_bytes=head.get("ContentLength", 0), mime=_sniff(head_bytes or b""))

    def local_path(self, ref: BlobRef) -> Path | None:
        return self.fallback.local_path(ref) if self.fallback is not None else None

    def delete(self, ref: BlobRef) -> None:
        """Delete a blob and its derived variants from the bucket and, during transition, the local fallback."""
        key = self._key(ref)
        try:
            self._client.delete_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            raise _client_error("delete", exc) from exc
        except BotoCoreError as exc:
            raise _transport_error("delete", exc) from exc
        self._delete_prefix(f"{self.prefix}derived/{ref}/")
        if self.fallback is not None:
            self.fallback.delete(ref)
        logger.info("blob deleted %s", ref)

    def iter_refs(self) -> Iterator[BlobRef]:
        refs: set[str] = set()
        try:
            paginator = self._client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self.bucket, Prefix=f"{self.prefix}sha256/"):
                for item in page.get("Contents", []):
                    name = item["Key"].rsplit("/", 1)[-1]
                    if _HEX64.match(name):
                        refs.add(name)
        except ClientError as exc:
            raise _client_error("list", exc) from exc
        except BotoCoreError as exc:
            raise _transport_error("list", exc) from exc
        if self.fallback is not None:
            refs.update(self.fallback.iter_refs())
        for ref in sorted(refs):
            yield BlobRef(ref)

    def put_derived(self, ref: BlobRef, variant: str, data: bytes, mime: str) -> None:
        self._put(self._derived_key(ref, variant), data, mime)
        logger.debug("derived stored %s/%s (%d bytes, %s)", ref, variant, len(data), mime)

    def open_derived(self, ref: BlobRef, variant: str) -> bytes | None:
        data = self._get(self._derived_key(ref, variant))
        if data is not None:
            return data
        return self.fallback.open_derived(ref, variant) if self.fallback is not None else None

    def clear_derived(self) -> None:
        deleted = self._delete_prefix(f"{self.prefix}derived/")
        if self.fallback is not None:
            self.fallback.clear_derived()
        logger.info("derived blob cache cleared (%d object(s))", deleted)

    def clear_tmp(self) -> int:
        """S3 writes are single atomic PUTs; only the local fallback stages interrupted uploads."""
        return self.fallback.clear_tmp() if self.fallback is not None else 0

    # ------------------------------------------------------------ public delivery
    def public_url(self, ref: BlobRef, variant: str) -> str | None:
        """The public object URL of a rendition when a public base is configured, else None."""
        if self.public_base_url is None:
            return None
        return f"{self.public_base_url}/{self._derived_key(ref, variant)}"


# ------------------------------------------------------------ backfill
@dataclass(frozen=True, kw_only=True)
class BackfillReport:
    """Outcome of copying a local blob directory into the bucket."""

    scanned: int = 0
    copied: int = 0
    skipped: int = 0
    bytes_copied: int = 0
    derived_copied: int = 0
    derived_skipped: int = 0
    failures: tuple[tuple[str, str], ...] = field(default_factory=tuple)

    @property
    def ok(self) -> bool:
        return not self.failures


def _backfill_originals(
    source: LocalFsBlobStore, target: S3BlobStore
) -> tuple[int, int, int, int, list[tuple[str, str]]]:
    scanned = copied = skipped = bytes_copied = 0
    failures: list[tuple[str, str]] = []
    for ref in source.iter_refs():
        scanned += 1
        try:
            data = source.read(ref)
            if hashlib.sha256(data).hexdigest() != ref:
                failures.append((ref, "source digest mismatch"))
                continue
            head = target._head(target._key(ref))
            if head is not None and head.get("ContentLength") == len(data):
                skipped += 1
                continue
            target.put(data, mime=source.stat(ref).mime)
            round_trip = target.read(ref)
            if hashlib.sha256(round_trip).hexdigest() != ref or len(round_trip) != len(data):
                failures.append((ref, "round-trip verification failed"))
                continue
            copied += 1
            bytes_copied += len(data)
        except (DomainError, OSError) as exc:
            failures.append((ref, str(exc)))
    return scanned, copied, skipped, bytes_copied, failures


def _backfill_derived(source: LocalFsBlobStore, target: S3BlobStore) -> tuple[int, int, list[tuple[str, str]]]:
    copied = skipped = 0
    failures: list[tuple[str, str]] = []
    for ref, variant in source.iter_derived():
        try:
            data = source.open_derived(ref, variant)
            if data is None:
                continue
            if target._head(target._derived_key(ref, variant)) is not None:
                skipped += 1
                continue
            target.put_derived(ref, variant, data, "image/webp")
            if target.open_derived(ref, variant) != data:
                failures.append((f"{ref}/{variant}", "round-trip verification failed"))
                continue
            copied += 1
        except (DomainError, OSError) as exc:
            failures.append((f"{ref}/{variant}", str(exc)))
    return copied, skipped, failures


def backfill_local_to_s3(
    source: LocalFsBlobStore, target: S3BlobStore, *, include_derived: bool = True
) -> BackfillReport:
    """Copy local originals and renditions into the bucket, verifying every copied object.

    Idempotent: an object already present with the same size is skipped. A copied original is re-downloaded and
    re-hashed against its digest; a copied rendition must round-trip byte for byte. Failures are collected per
    object so one bad file does not stop the migration; the report lists them and ``ok`` is False.
    """
    scanned, copied, skipped, bytes_copied, failures = _backfill_originals(source, target)
    derived_copied = derived_skipped = 0
    if include_derived:
        derived_copied, derived_skipped, derived_failures = _backfill_derived(source, target)
        failures.extend(derived_failures)
    report = BackfillReport(
        scanned=scanned,
        copied=copied,
        skipped=skipped,
        bytes_copied=bytes_copied,
        derived_copied=derived_copied,
        derived_skipped=derived_skipped,
        failures=tuple(failures),
    )
    logger.info(
        "backfill scanned=%d copied=%d skipped=%d derived=%d failures=%d",
        scanned,
        copied,
        skipped,
        derived_copied,
        len(failures),
    )
    return report


__all__ = ["BackfillReport", "S3BlobStore", "backfill_local_to_s3"]
