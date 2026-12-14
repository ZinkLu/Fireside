"""Content-addressed media files and their variants."""

from __future__ import annotations

import hashlib
import io
import logging
import os
import re
import shutil
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO

from fireside_kernel.blobs import BlobInfo, BlobRef
from fireside_kernel.errors import DomainError, ErrorCode, ValidationError

logger = logging.getLogger(__name__)

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_VARIANT = re.compile(r"^[a-z0-9_-]{1,32}$")
_CHUNK = 1024 * 1024

_MAGIC: tuple[tuple[bytes, int, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", 0, "image/png"),
    (b"\xff\xd8\xff", 0, "image/jpeg"),
    (b"WEBP", 8, "image/webp"),
    (b"WAVE", 8, "audio/wav"),
    (b"OggS", 0, "audio/ogg"),
    (b"fLaC", 0, "audio/flac"),
    (b"ID3", 0, "audio/mpeg"),
)


def _sniff(head: bytes) -> str:
    for magic, off, mime in _MAGIC:
        if head[off : off + len(magic)] == magic:
            return mime
    return "application/octet-stream"


def _check_ref(ref: str) -> str:
    if not isinstance(ref, str) or not _HEX64.match(ref):
        raise ValidationError("Invalid content identifier", {"ref": f"{ref}"[:80]})
    return ref


class LocalFsBlobStore:
    def __init__(self, root: str | Path, *, clean_tmp: bool = True, initialize: bool = True) -> None:
        self.root = Path(root)
        self._objects = self.root / "sha256"
        self._derived = self.root / "derived"
        self._tmp = self.root / "tmp"
        if initialize:
            for directory in (self._objects, self._derived, self._tmp):
                directory.mkdir(parents=True, exist_ok=True)
        cleared = self.clear_tmp() if initialize and clean_tmp else 0
        logger.info("LocalFsBlobStore ready root=%s (cleared %d tmp file(s))", self.root, cleared)

    def clear_tmp(self) -> int:
        """Remove interrupted uploads while holding the writer lock."""
        if not self._tmp.is_dir():
            return 0
        cleared = 0
        for leftover in self._tmp.iterdir():
            try:
                if leftover.is_dir():
                    shutil.rmtree(leftover)
                else:
                    leftover.unlink()
                cleared += 1
            except OSError:
                logger.warning("could not remove leftover tmp file %s", leftover)
        return cleared

    def _path(self, ref: str) -> Path:
        ref = _check_ref(ref)
        return self._objects / ref[:2] / ref[2:4] / ref

    def _derived_path(self, ref: str, variant: str) -> Path:
        ref = _check_ref(ref)
        if not _VARIANT.match(variant):
            raise ValidationError("Invalid media variant", {"variant": variant})
        return self._derived / ref / variant

    def put(self, data: bytes | BinaryIO, *, mime: str) -> BlobInfo:
        """Write content under its digest."""
        stream: BinaryIO = io.BytesIO(data) if isinstance(data, bytes | bytearray | memoryview) else data
        h = hashlib.sha256()
        size = 0
        tmp = self._tmp / uuid.uuid4().hex
        try:
            with open(tmp, "wb") as f:
                while True:
                    chunk = stream.read(_CHUNK)
                    if not chunk:
                        break
                    h.update(chunk)
                    f.write(chunk)
                    size += len(chunk)
                f.flush()
                os.fsync(f.fileno())
        except OSError as exc:
            tmp.unlink(missing_ok=True)
            logger.exception("blob write failed")
            reason = "disk_full" if getattr(exc, "errno", None) == 28 else "io_error"
            raise DomainError(ErrorCode.E_INTERNAL, "Failed to store media file", {"reason": reason}) from exc
        ref = BlobRef(h.hexdigest())
        target = self._path(ref)
        if target.exists():
            tmp.unlink(missing_ok=True)
            logger.debug("blob %s already present (%d bytes)", ref, size)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            os.chmod(tmp, 0o644)
            os.replace(tmp, target)
            self._fsync_dir(target.parent)
            logger.info("blob stored %s (%d bytes, %s)", ref, size, mime)
        return BlobInfo(ref=ref, size_bytes=size, mime=mime)

    @staticmethod
    def _fsync_dir(path: Path) -> None:
        try:
            fd = os.open(path, os.O_RDONLY)
        except OSError:
            return
        try:
            os.fsync(fd)
        except OSError:
            pass
        finally:
            os.close(fd)

    def _missing(self, ref: str) -> DomainError:
        logger.warning("blob missing %s", ref)
        return DomainError(ErrorCode.E_MEDIA_CONTENT_MISSING, "Media file missing", {"ref": ref})

    def open(self, ref: BlobRef) -> BinaryIO:
        p = self._path(ref)
        try:
            return open(p, "rb")  # noqa: SIM115 - The caller closes the stream.
        except FileNotFoundError as exc:
            raise self._missing(ref) from exc

    def read(self, ref: BlobRef) -> bytes:
        p = self._path(ref)
        try:
            return p.read_bytes()
        except FileNotFoundError as exc:
            raise self._missing(ref) from exc

    def exists(self, ref: BlobRef) -> bool:
        try:
            return self._path(ref).is_file()
        except ValidationError:
            return False

    def stat(self, ref: BlobRef) -> BlobInfo:
        p = self._path(ref)
        try:
            size = p.stat().st_size
            with open(p, "rb") as f:
                head = f.read(16)
        except FileNotFoundError as exc:
            raise self._missing(ref) from exc
        return BlobInfo(ref=ref, size_bytes=size, mime=_sniff(head))

    def local_path(self, ref: BlobRef) -> Path | None:
        p = self._path(ref)
        return p if p.is_file() else None

    def delete(self, ref: BlobRef) -> None:
        """Delete a blob and its derived variants."""
        p = self._path(ref)
        p.unlink(missing_ok=True)
        shutil.rmtree(self._derived / ref, ignore_errors=True)
        logger.info("blob deleted %s", ref)

    def iter_refs(self) -> Iterator[BlobRef]:
        for a in sorted(self._objects.iterdir()) if self._objects.exists() else []:
            if not a.is_dir():
                continue
            for b in sorted(a.iterdir()):
                if not b.is_dir():
                    continue
                for f in sorted(b.iterdir()):
                    if f.is_file() and _HEX64.match(f.name):
                        yield BlobRef(f.name)

    def put_derived(self, ref: BlobRef, variant: str, data: bytes, mime: str) -> None:
        p = self._derived_path(ref, variant)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._tmp / uuid.uuid4().hex
        tmp.write_bytes(data)
        os.replace(tmp, p)
        logger.debug("derived stored %s/%s (%d bytes, %s)", ref, variant, len(data), mime)

    def open_derived(self, ref: BlobRef, variant: str) -> bytes | None:
        p = self._derived_path(ref, variant)
        try:
            return p.read_bytes()
        except FileNotFoundError:
            return None

    def iter_derived(self) -> Iterator[tuple[BlobRef, str]]:
        """Enumerate stored renditions as (digest, variant) pairs, in sorted order."""
        for ref_dir in sorted(self._derived.iterdir()) if self._derived.exists() else []:
            if not ref_dir.is_dir() or not _HEX64.match(ref_dir.name):
                continue
            for variant in sorted(ref_dir.iterdir()):
                if variant.is_file() and _VARIANT.match(variant.name):
                    yield BlobRef(ref_dir.name), variant.name

    def clear_derived(self) -> None:
        shutil.rmtree(self._derived, ignore_errors=True)
        self._derived.mkdir(parents=True, exist_ok=True)
        logger.info("derived blob cache cleared under %s", self._derived)


__all__ = ["LocalFsBlobStore"]
