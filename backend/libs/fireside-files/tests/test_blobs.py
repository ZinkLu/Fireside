"""Content-addressed blob storage: on-disk layout, digests, variants and failure modes."""

from __future__ import annotations

import errno
import hashlib
import io
import os
import stat

import pytest
from fireside_kernel.blobs import BlobInfo
from fireside_kernel.errors import DomainError, ErrorCode, ValidationError

from fireside_files.blobs import LocalFsBlobStore


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_content_is_stored_under_its_sha256_digest(tmp_path):
    store = LocalFsBlobStore(tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["derived", "sha256", "tmp"]
    info = store.put(b"hello", mime="text/plain")
    ref = digest(b"hello")
    assert info == BlobInfo(ref=ref, size_bytes=5, mime="text/plain")
    path = tmp_path / "sha256" / ref[:2] / ref[2:4] / ref
    assert path.read_bytes() == b"hello"
    assert stat.S_IMODE(path.stat().st_mode) == 0o644
    assert store.local_path(ref) == path
    assert list((tmp_path / "tmp").iterdir()) == []


def test_identical_content_is_stored_once(tmp_path):
    store = LocalFsBlobStore(tmp_path)
    first = store.put(b"same", mime="image/png")
    second = store.put(io.BytesIO(b"same"), mime="audio/ogg")
    assert first.ref == second.ref
    assert second.mime == "audio/ogg"  # The store keeps no MIME type; put echoes the caller's.
    assert list(store.iter_refs()) == [first.ref]
    assert list((tmp_path / "tmp").iterdir()) == []


def test_streams_and_buffers_hash_their_whole_content(tmp_path):
    store = LocalFsBlobStore(tmp_path)
    large = bytes(range(256)) * 5000  # More than one 1 MiB read chunk.
    info = store.put(io.BytesIO(large), mime="application/octet-stream")
    assert (info.ref, info.size_bytes) == (digest(large), len(large))
    assert store.read(info.ref) == large
    for buffer in (bytearray(b"abc"), memoryview(b"abc")):
        assert store.put(buffer, mime="text/plain").ref == digest(b"abc")


def test_reads_return_the_stored_bytes(tmp_path):
    store = LocalFsBlobStore(tmp_path)
    data = b"\x89PNG\r\n\x1a\n" + bytes(24)
    ref = store.put(data, mime="image/png").ref
    assert store.exists(ref)
    assert store.read(ref) == data
    with store.open(ref) as stream:
        assert stream.read() == data
    assert store.stat(ref) == BlobInfo(ref=ref, size_bytes=len(data), mime="image/png")
    assert digest(store.read(ref)) == ref


@pytest.mark.parametrize(
    "head,mime",
    [
        (b"\x89PNG\r\n\x1a\n", "image/png"),
        (b"\xff\xd8\xff\xe0", "image/jpeg"),
        (b"RIFF\x24\x00\x00\x00WEBPVP8 ", "image/webp"),
        (b"RIFF\x24\x00\x00\x00WAVEfmt ", "audio/wav"),
        (b"OggS\x00\x02", "audio/ogg"),
        (b"fLaC\x80\x00\x00\x22", "audio/flac"),
        (b"ID3\x04\x00\x00", "audio/mpeg"),
        (b"\xff\xfb\x90\x00", "application/octet-stream"),  # stat does not recognise bare MPEG frames.
        (b"GIF89a", "application/octet-stream"),
        (b"", "application/octet-stream"),
    ],
)
def test_stat_sniffs_the_format_from_the_leading_bytes(tmp_path, head, mime):
    store = LocalFsBlobStore(tmp_path)
    ref = store.put(head + bytes(16), mime="text/plain").ref
    assert store.stat(ref).mime == mime


def test_missing_content_raises_content_missing(tmp_path):
    store = LocalFsBlobStore(tmp_path)
    ref = digest(b"never stored")
    for read in (store.read, store.open, store.stat):
        with pytest.raises(DomainError) as exc:
            read(ref)
        assert exc.value.code == ErrorCode.E_MEDIA_CONTENT_MISSING
        assert (exc.value.message, exc.value.details) == ("Media file missing", {"ref": ref})
    assert not store.exists(ref)
    assert store.local_path(ref) is None
    assert store.open_derived(ref, "thumb") is None


@pytest.mark.parametrize("ref", ["", "abc", "../" + "0" * 61, "A" * 64, "g" * 64, "0" * 65])
def test_malformed_refs_never_reach_the_disk(tmp_path, ref):
    store = LocalFsBlobStore(tmp_path)
    calls = (
        store.read,
        store.open,
        store.stat,
        store.local_path,
        store.delete,
        lambda r: store.put_derived(r, "thumb", b"x", "image/webp"),
        lambda r: store.open_derived(r, "thumb"),
    )
    for call in calls:
        with pytest.raises(ValidationError) as exc:
            call(ref)
        assert (exc.value.message, exc.value.details) == ("Invalid content identifier", {"ref": ref[:80]})
    assert store.exists(ref) is False


def test_derived_variants_live_under_their_source_digest(tmp_path):
    store = LocalFsBlobStore(tmp_path)
    ref = store.put(b"original", mime="image/png").ref
    store.put_derived(ref, "thumb", b"small", "image/webp")
    assert (tmp_path / "derived" / ref / "thumb").read_bytes() == b"small"
    assert store.open_derived(ref, "thumb") == b"small"
    assert store.open_derived(ref, "card") is None
    store.clear_derived()
    assert store.open_derived(ref, "thumb") is None
    assert (tmp_path / "derived").is_dir() and not any((tmp_path / "derived").iterdir())
    assert store.read(ref) == b"original"


@pytest.mark.parametrize("variant", ["", "Thumb", "../thumb", "a/b", "x" * 33])
def test_variant_names_are_validated(tmp_path, variant):
    store = LocalFsBlobStore(tmp_path)
    ref = store.put(b"original", mime="image/png").ref
    for call in (lambda: store.put_derived(ref, variant, b"x", "image/webp"), lambda: store.open_derived(ref, variant)):
        with pytest.raises(ValidationError) as exc:
            call()
        assert (exc.value.message, exc.value.details) == ("Invalid media variant", {"variant": variant})
    assert not (tmp_path / "derived" / ref).exists()


def test_delete_removes_content_and_its_variants(tmp_path):
    store = LocalFsBlobStore(tmp_path)
    keep = store.put(b"keep", mime="text/plain").ref
    ref = store.put(b"drop", mime="text/plain").ref
    store.put_derived(ref, "thumb", b"t", "image/webp")
    store.delete(ref)
    assert not store.exists(ref) and not (tmp_path / "derived" / ref).exists()
    store.delete(ref)  # Deleting again is harmless.
    assert list(store.iter_refs()) == [keep]


def test_iteration_yields_sorted_digests_and_skips_stray_files(tmp_path):
    store = LocalFsBlobStore(tmp_path)
    refs = sorted(store.put(bytes([i]), mime="application/octet-stream").ref for i in range(5))
    objects = tmp_path / "sha256"
    (objects / "README").write_text("not a fan-out directory")
    (objects / refs[0][:2] / "stray.txt").write_text("not a fan-out directory either")
    (objects / refs[0][:2] / refs[0][2:4] / "notes.txt").write_text("not a digest")
    assert list(store.iter_refs()) == refs


def test_read_only_store_creates_nothing(tmp_path):
    root = tmp_path / "blobs"
    store = LocalFsBlobStore(root, initialize=False)
    assert not root.exists()
    assert list(store.iter_refs()) == []
    assert not store.exists(digest(b"anything"))


def test_interrupted_uploads_are_cleared_only_when_asked(tmp_path):
    LocalFsBlobStore(tmp_path)
    (tmp_path / "tmp" / "partial").write_bytes(b"half")
    (tmp_path / "tmp" / "chunked").mkdir()
    store = LocalFsBlobStore(tmp_path, clean_tmp=False)
    assert sorted(p.name for p in (tmp_path / "tmp").iterdir()) == ["chunked", "partial"]
    assert store.clear_tmp() == 2
    assert list((tmp_path / "tmp").iterdir()) == []
    (tmp_path / "tmp" / "partial").write_bytes(b"half")
    LocalFsBlobStore(tmp_path)  # By default construction clears leftovers.
    assert list((tmp_path / "tmp").iterdir()) == []


class _FailingStream(io.RawIOBase):
    def __init__(self, code: int) -> None:
        self.code = code

    def read(self, size: int = -1) -> bytes:
        raise OSError(self.code, os.strerror(self.code))


@pytest.mark.parametrize("code,reason", [(errno.ENOSPC, "disk_full"), (errno.EIO, "io_error")])
def test_failed_writes_leave_no_partial_file(tmp_path, code, reason):
    store = LocalFsBlobStore(tmp_path)
    with pytest.raises(DomainError) as exc:
        store.put(_FailingStream(code), mime="application/octet-stream")
    assert exc.value.code == ErrorCode.E_INTERNAL
    assert (exc.value.message, exc.value.details) == ("Failed to store media file", {"reason": reason})
    assert list((tmp_path / "tmp").iterdir()) == []
    assert list(store.iter_refs()) == []
