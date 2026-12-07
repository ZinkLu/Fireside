"""Image inspection: supported formats, decoding failures, previews and metadata removal."""

from __future__ import annotations

import io

import pytest
from fireside_kernel.errors import DomainError, ErrorCode
from PIL import Image, PngImagePlugin

from fireside_files.probes import PillowImageProbe


def encode(im: Image.Image, fmt: str, **options) -> bytes:
    buf = io.BytesIO()
    im.save(buf, format=fmt, **options)
    return buf.getvalue()


def jpeg_with_exif(size=(80, 60), orientation: int | None = None) -> bytes:
    exif = Image.Exif()
    exif[0x010F] = "SecretCam"  # Make
    exif[0x8825] = {1: "N", 2: (30.0, 15.0, 0.0), 3: "E", 4: (120.0, 10.0, 0.0)}  # GPS
    if orientation is not None:
        exif[0x0112] = orientation
    return encode(Image.new("RGB", size, (10, 120, 200)), "JPEG", exif=exif.tobytes())


def opened(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data))


@pytest.mark.parametrize("fmt,mime", [("PNG", "image/png"), ("JPEG", "image/jpeg"), ("WEBP", "image/webp")])
def test_probe_reports_mime_and_size(fmt, mime):
    assert PillowImageProbe().probe(encode(Image.new("RGB", (40, 30), (200, 40, 40)), fmt)) == (mime, 40, 30)


def test_probe_refuses_other_formats_and_undecodable_bytes():
    probe = PillowImageProbe()
    with pytest.raises(DomainError) as exc:
        probe.probe(encode(Image.new("RGB", (4, 4)), "GIF"))
    assert exc.value.code == ErrorCode.E_MEDIA_UNSUPPORTED
    assert (exc.value.message, exc.value.details) == ("Unsupported image format", {"format": "GIF"})
    with pytest.raises(DomainError) as exc:
        probe.probe(b"\x89PNG\r\n\x1a\ntruncated")
    assert exc.value.code == ErrorCode.E_MEDIA_UNSUPPORTED
    assert (exc.value.message, exc.value.details) == ("Could not read the image", {"reason": "decode"})


@pytest.mark.parametrize("mode", ["RGB", "RGBA", "P", "L"])
def test_thumbnail_is_a_bounded_webp(mode):
    out, mime = PillowImageProbe().thumbnail(encode(Image.new(mode, (600, 300)), "PNG"), 256)
    preview = opened(out)
    assert (mime, preview.format, preview.size) == ("image/webp", "WEBP", (256, 128))


def test_thumbnail_never_enlarges_and_follows_exif_orientation():
    probe = PillowImageProbe()
    small, _ = probe.thumbnail(encode(Image.new("RGB", (100, 50)), "PNG"), 256)
    assert opened(small).size == (100, 50)
    rotated, _ = probe.thumbnail(jpeg_with_exif(size=(80, 60), orientation=6), 256)
    assert opened(rotated).size == (60, 80)


def test_thumbnail_crops_the_box_before_scaling():
    im = Image.new("RGB", (900, 600), (0, 0, 255))
    im.paste((255, 0, 0), (300, 100, 700, 500))
    probe = PillowImageProbe()
    face, mime = probe.thumbnail(encode(im, "PNG"), 256, box=(300, 100, 700, 500))
    out = opened(face)
    assert (mime, out.size) == ("image/webp", (256, 256))
    assert all(abs(a - b) <= 8 for a, b in zip(out.convert("RGB").getpixel((5, 5)), (255, 0, 0)))
    small, _ = probe.thumbnail(encode(im, "PNG"), 256, box=(0, 0, 100, 100))
    assert opened(small).size == (100, 100)


def test_thumbnail_uses_the_requested_encoder_settings():
    data = encode(Image.frombytes("RGB", (300, 300), bytes(range(256)) * 1054 + bytes(276)), "PNG")
    probe = PillowImageProbe()
    low, _ = probe.thumbnail(data, 256, quality=10, method=0)
    high, _ = probe.thumbnail(data, 256, quality=95, method=6)
    assert len(low) < len(high)


def test_strip_metadata_removes_exif_and_applies_orientation():
    data = jpeg_with_exif(size=(80, 60), orientation=6)
    assert opened(data).getexif()
    clean = PillowImageProbe().strip_metadata(data)
    out = opened(clean)
    assert (out.format, out.size) == ("JPEG", (60, 80))
    assert not out.getexif() and b"SecretCam" not in clean


def test_strip_metadata_drops_png_text_and_keeps_palette_transparency():
    im = Image.new("P", (8, 8))
    im.putpalette([0, 0, 0, 255, 0, 0] + [0] * 762)
    info = PngImagePlugin.PngInfo()
    info.add_text("Author", "Secret Author")
    clean = PillowImageProbe().strip_metadata(encode(im, "PNG", pnginfo=info, transparency=0))
    out = opened(clean)
    assert (out.format, out.mode, out.info.get("transparency")) == ("PNG", "P", 0)
    assert "Author" not in out.info and b"Secret Author" not in clean


def test_strip_metadata_keeps_webp_lossless_and_animated():
    probe = PillowImageProbe()
    still = probe.strip_metadata(encode(Image.new("RGB", (8, 8), (12, 34, 56)), "WEBP", lossless=True))
    assert opened(still).convert("RGB").getpixel((3, 3)) == (12, 34, 56)
    frames = [Image.new("RGB", (16, 16), (i * 60, 0, 0)) for i in range(3)]
    animated = encode(frames[0], "WEBP", save_all=True, append_images=frames[1:], duration=100, loop=0)
    out = opened(probe.strip_metadata(animated))
    assert (out.format, out.n_frames) == ("WEBP", 3)


def test_strip_metadata_refuses_other_formats():
    with pytest.raises(DomainError) as exc:
        PillowImageProbe().strip_metadata(encode(Image.new("RGB", (4, 4)), "GIF"))
    assert exc.value.code == ErrorCode.E_MEDIA_UNSUPPORTED
    assert (exc.value.message, exc.value.details) == ("Unsupported image format", {"format": "GIF"})


def test_transparent_renditions_keep_edge_colour_without_a_matte():
    image = Image.new("RGBA", (1800, 1800), (240, 40, 20, 0))
    image.paste((240, 40, 20, 128), (360, 360, 1440, 1440))
    probe = PillowImageProbe()
    for size in (256, 1024, 1600):
        data, _ = probe.thumbnail(encode(image, "PNG"), size)
        result = opened(data).convert("RGBA")
        assert result.size == (size, size)
        red, green, blue, alpha = result.getpixel((size // 2, size // 2))
        assert alpha == 128
        assert abs(red - 240) < 8 and abs(green - 40) < 8 and abs(blue - 20) < 8
        assert result.getpixel((0, 0))[3] == 0
