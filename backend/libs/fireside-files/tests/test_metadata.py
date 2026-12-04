"""Lossless metadata removal: PNG and WebP keep their image chunks byte for byte."""

from __future__ import annotations

import io
import random
import struct
import time

import pytest
from fireside_kernel.errors import DomainError, ErrorCode
from PIL import Image, PngImagePlugin

from fireside_files.metadata import strip_png_metadata, strip_webp_metadata
from fireside_files.probes import PillowImageProbe

PNG_METADATA = {"tEXt", "zTXt", "iTXt", "eXIf", "tIME"}


def noise(size: tuple[int, int], mode: str = "RGB", seed: int = 7) -> Image.Image:
    """An image that compresses poorly, like a painted master."""
    bands = len(mode)
    return Image.frombytes(mode, size, random.Random(seed).randbytes(size[0] * size[1] * bands))


def encode(im: Image.Image, fmt: str, **options) -> bytes:
    buf = io.BytesIO()
    im.save(buf, format=fmt, **options)
    return buf.getvalue()


def exif_bytes() -> bytes:
    exif = Image.Exif()
    exif[0x010F] = "SecretCam"  # Make
    exif[0x8825] = {1: "N", 2: (30.0, 15.0, 0.0), 3: "E", 4: (120.0, 10.0, 0.0)}  # GPS
    return exif.tobytes()


def png_with_metadata(im: Image.Image) -> bytes:
    info = PngImagePlugin.PngInfo()
    info.add_text("Author", "Secret Author")
    info.add_text("parameters", "secret prompt", zip=True)
    info.add_itxt("Description", "secret description", lang="en", tkey="Beschreibung")
    info.add(b"tIME", struct.pack(">HBBBBB", 2026, 12, 3, 10, 0, 0))
    info.add(b"sRGB", b"\x00")
    info.add(b"prVt", b"private provenance")
    return encode(im, "PNG", pnginfo=info, exif=exif_bytes())


def png_chunks(data: bytes) -> list[tuple[str, bytes]]:
    out, pos = [], 8
    while pos < len(data):
        length, kind = struct.unpack_from(">I4s", data, pos)
        out.append((kind.decode(), data[pos + 8 : pos + 8 + length]))
        pos += 12 + length
    return out


def webp_chunks(data: bytes) -> list[tuple[str, bytes]]:
    out, pos, end = [], 12, 8 + struct.unpack_from("<I", data, 4)[0]
    while pos < end:
        fourcc, size = struct.unpack_from("<4sI", data, pos)
        out.append((fourcc.decode(), data[pos + 8 : pos + 8 + size]))
        pos += 8 + size + size % 2
    return out


def pixels(data: bytes) -> bytes:
    with Image.open(io.BytesIO(data)) as im:
        return im.convert("RGBA").tobytes()


def forbid_pillow(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail the test if an image is decoded or encoded from here on."""

    def refuse(*_args, **_kwargs):
        raise AssertionError("Pillow must not run")

    monkeypatch.setattr(Image, "open", refuse)
    monkeypatch.setattr(Image.Image, "save", refuse)


def test_png_drops_metadata_chunks_and_keeps_the_image_chunks(monkeypatch):
    source = png_with_metadata(noise((64, 48)))
    before = png_chunks(source)
    assert PNG_METADATA | {"prVt", "sRGB"} <= {kind for kind, _ in before}
    forbid_pillow(monkeypatch)
    clean = PillowImageProbe().strip_metadata(source + b"trailing bytes after IEND")
    after = png_chunks(clean)
    assert [kind for kind, _ in after] == [kind for kind, _ in before if kind not in PNG_METADATA | {"prVt"}]
    assert [chunk for chunk in after if chunk[0] == "IDAT"] == [chunk for chunk in before if chunk[0] == "IDAT"]
    removed = sum(12 + len(body) for kind, body in before if kind in PNG_METADATA | {"prVt"})
    assert len(clean) == len(source) - removed
    for secret in (b"Secret Author", b"secret prompt", b"secret description", b"SecretCam", b"private provenance"):
        assert secret not in clean


def test_masters_without_metadata_keep_every_byte(monkeypatch):
    png = encode(noise((32, 32)), "PNG")
    webp = encode(noise((32, 32)), "WEBP", quality=80)
    forbid_pillow(monkeypatch)
    probe = PillowImageProbe()
    assert probe.strip_metadata(png) is png
    assert probe.strip_metadata(webp) == webp


def test_png_pixels_and_animation_survive():
    frames = [noise((24, 16), seed=i) for i in range(3)]
    still = png_with_metadata(frames[0])
    assert pixels(strip_png_metadata(still)) == pixels(still)
    animated = encode(frames[0], "PNG", save_all=True, append_images=frames[1:], duration=100, loop=0)
    clean = strip_png_metadata(animated)
    assert clean == animated
    with Image.open(io.BytesIO(clean)) as out:
        assert out.n_frames == 3


def test_png_palette_transparency_is_kept():
    im = Image.new("P", (8, 8))
    im.putpalette([0, 0, 0, 255, 0, 0] + [0] * 762)
    info = PngImagePlugin.PngInfo()
    info.add_text("Author", "Secret Author")
    clean = strip_png_metadata(encode(im, "PNG", pnginfo=info, transparency=0))
    with Image.open(io.BytesIO(clean)) as out:
        assert (out.mode, out.info.get("transparency")) == ("P", 0)
        assert "Author" not in out.info


@pytest.mark.parametrize("lossless", [False, True])
def test_webp_drops_exif_and_xmp_and_clears_their_flags(lossless):
    source = encode(noise((64, 48)), "WEBP", quality=80, lossless=lossless, exif=exif_bytes(), xmp=b"<x:secret/>")
    before = webp_chunks(source)
    assert {"VP8X", "EXIF", "XMP "} <= {kind for kind, _ in before}
    assert before[0][1][0] & 0x0C == 0x0C
    clean = strip_webp_metadata(source)
    after = webp_chunks(clean)
    assert [kind for kind, _ in after] == [kind for kind, _ in before if kind not in ("EXIF", "XMP ")]
    assert after[0][1][0] & 0x0C == 0
    assert after[0][1][1:] == before[0][1][1:]
    assert after[1:] == [chunk for chunk in before[1:] if chunk[0] not in ("EXIF", "XMP ")]
    removed = sum(8 + len(body) + len(body) % 2 for kind, body in before if kind in ("EXIF", "XMP "))
    assert len(clean) == len(source) - removed
    assert b"SecretCam" not in clean and b"secret" not in clean
    assert pixels(clean) == pixels(source)


def test_webp_without_metadata_keeps_every_byte():
    lossy = encode(noise((64, 48)), "WEBP", quality=80)
    assert strip_webp_metadata(lossy) == lossy
    frames = [noise((16, 16), seed=i) for i in range(3)]
    animated = encode(frames[0], "WEBP", save_all=True, append_images=frames[1:], duration=100, loop=0)
    assert strip_webp_metadata(animated) == animated


@pytest.mark.parametrize(
    "data",
    [
        b"\x89PNG\r\n\x1a\n",
        b"\x89PNG\r\n\x1a\n" + struct.pack(">I4s", 1000, b"IHDR") + b"short",
        b"\x89PNG\r\n\x1a\n" + struct.pack(">I4s", 0, b"I\x00DR") + b"\x00" * 4,
        b"RIFF" + struct.pack("<I", 1000) + b"WEBPVP8 ",
        b"RIFF" + struct.pack("<I", 12) + b"WEBP" + b"VP8 " + struct.pack("<I", 99),
        b"RIFF" + struct.pack("<I", 12) + b"WEBP" + b"XMP " + struct.pack("<I", 0),
    ],
)
def test_malformed_containers_are_refused(data):
    strip = strip_png_metadata if data.startswith(b"\x89PNG") else strip_webp_metadata
    with pytest.raises(DomainError) as exc:
        strip(data)
    assert exc.value.code == ErrorCode.E_MEDIA_UNSUPPORTED
    assert (exc.value.message, exc.value.details) == ("Could not read the image", {"reason": "decode"})


def legacy_strip(data: bytes) -> bytes:
    """The previous strip_metadata: decode and re-encode, PNG unoptimised and WebP lossless."""
    with Image.open(io.BytesIO(data)) as im:
        im.load()
        fmt = im.format
        clean = Image.new(im.mode, im.size)
        clean.paste(im)
    options = {"lossless": True} if fmt == "WEBP" else {"optimize": False}
    return encode(clean, fmt or "PNG", **options)


@pytest.mark.parametrize("fmt", ["PNG", "WEBP"])
def test_probe_strip_never_grows_the_master_and_skips_the_encoder(fmt):
    im = noise((768, 1024))
    source = png_with_metadata(im) if fmt == "PNG" else encode(im, "WEBP", quality=82, exif=exif_bytes())
    probe = PillowImageProbe()
    started = time.perf_counter()
    clean = probe.strip_metadata(source)
    elapsed = time.perf_counter() - started
    started = time.perf_counter()
    legacy = legacy_strip(source)
    legacy_elapsed = time.perf_counter() - started
    assert len(clean) <= len(source)
    assert pixels(clean) == pixels(source)
    assert elapsed * 10 < legacy_elapsed, (elapsed, legacy_elapsed)
    if fmt == "WEBP":
        assert len(legacy) > 2 * len(source), "The lossless re-encode inflated lossy masters"
