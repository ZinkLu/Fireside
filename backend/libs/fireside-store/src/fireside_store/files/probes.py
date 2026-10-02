"""图像 / 音频探测（``fireside_media.domain.ports.ImageProbe`` / ``AudioProbe`` 的实现）。

- ``PillowImageProbe``：尺寸、缩略图（WebP）、去 EXIF / XMP / GPS（重新编码，保持方向）。
- ``SimpleAudioProbe``：mime 按魔数；时长 wav 用标准库 ``wave``，flac / mp3 / ogg 尽力而为。
"""

from __future__ import annotations

import io
import logging
import struct
import wave

from fireside_kernel.errors import DomainError, ErrorCode

logger = logging.getLogger(__name__)

_FORMAT_MIME = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}


class PillowImageProbe:
    def __init__(self, *, jpeg_quality: int = 95, thumb_quality: int = 82) -> None:
        self.jpeg_quality = jpeg_quality
        self.thumb_quality = thumb_quality

    @staticmethod
    def _open(data: bytes):  # type: ignore[no-untyped-def]
        from PIL import Image  # noqa: PLC0415

        try:
            im = Image.open(io.BytesIO(data))
            im.load()
        except Exception as exc:  # noqa: BLE001
            logger.warning("image decode failed: %s", exc)
            raise DomainError(ErrorCode.E_MEDIA_UNSUPPORTED, "这张图片无法读取", {"reason": "decode"}) from exc
        return im

    def probe(self, data: bytes) -> tuple[str, int, int]:
        im = self._open(data)
        mime = _FORMAT_MIME.get(im.format or "")
        if mime is None:
            raise DomainError(ErrorCode.E_MEDIA_UNSUPPORTED, "不支持这种图片格式", {"format": im.format})
        w, h = im.size
        logger.debug("image probe %s %dx%d", mime, w, h)
        return mime, w, h

    def thumbnail(self, data: bytes, max_px: int) -> tuple[bytes, str]:
        from PIL import ImageOps  # noqa: PLC0415

        im = self._open(data)
        im = ImageOps.exif_transpose(im) or im
        if im.mode not in ("RGB", "RGBA"):
            im = im.convert("RGBA" if "A" in im.getbands() or im.mode == "P" else "RGB")
        im = im.copy()
        im.thumbnail((max_px, max_px))
        buf = io.BytesIO()
        im.save(buf, format="WEBP", quality=self.thumb_quality, method=4)
        out = buf.getvalue()
        logger.debug("thumbnail %dpx → %d bytes", max_px, len(out))
        return out, "image/webp"

    def _save_options(self, fmt: str) -> dict[str, object]:
        """静态图重新编码的参数：JPEG 有损重压，WEBP / PNG 保持无损。"""
        if fmt == "JPEG":
            return {"quality": self.jpeg_quality, "optimize": True}
        if fmt == "WEBP":
            return {"lossless": True}
        if fmt == "PNG":
            return {"optimize": False}
        return {}

    def strip_metadata(self, data: bytes) -> bytes:
        """重新编码去掉 EXIF / XMP / 文本块（含 GPS）；JPEG 先按 EXIF 方向转正。动图保留全部帧。"""
        from PIL import Image, ImageOps  # noqa: PLC0415

        im = self._open(data)
        fmt = im.format
        if fmt not in _FORMAT_MIME:
            raise DomainError(ErrorCode.E_MEDIA_UNSUPPORTED, "不支持这种图片格式", {"format": fmt})
        buf = io.BytesIO()
        if getattr(im, "is_animated", False):
            frames: list[Image.Image] = []
            for i in range(getattr(im, "n_frames", 1)):
                im.seek(i)
                frames.append(im.copy())
            for f in frames:
                f.info = {}
            first = frames[0]
            first.save(buf, format=fmt, save_all=True, append_images=frames[1:], lossless=True)
        else:
            if fmt == "JPEG":
                im = ImageOps.exif_transpose(im) or im
            clean = Image.new(im.mode, im.size)
            clean.paste(im)
            palette = im.getpalette() if im.mode == "P" else None
            if palette:
                clean.putpalette(palette)
                if "transparency" in im.info:
                    clean.info["transparency"] = im.info["transparency"]
            clean.save(buf, format=fmt, **self._save_options(fmt))
        out = buf.getvalue()
        logger.debug("strip_metadata %s %d → %d bytes", fmt, len(data), len(out))
        return out


# ---------------------------------------------------------------------- audio
def _audio_mime(data: bytes) -> str | None:
    head = data[:12]
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "audio/wav"
    if head.startswith(b"OggS"):
        return "audio/ogg"
    if head.startswith(b"fLaC"):
        return "audio/flac"
    if head.startswith(b"ID3") or (len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0):
        return "audio/mpeg"
    return None


def _wav_ms(data: bytes) -> int | None:
    with wave.open(io.BytesIO(data), "rb") as w:
        rate = w.getframerate()
        return int(w.getnframes() * 1000 / rate) if rate else None


def _flac_ms(data: bytes) -> int | None:
    # STREAMINFO 紧跟在 "fLaC" 后的首个 metadata block
    if len(data) < 4 + 4 + 34:
        return None
    info = data[8 : 8 + 34]
    bits = int.from_bytes(info[10:18], "big")
    rate = bits >> 44
    total = bits & ((1 << 36) - 1)
    return int(total * 1000 / rate) if rate and total else None


_MP3_BITRATES = {  # MPEG-1 Layer III kbps
    1: 32,
    2: 40,
    3: 48,
    4: 56,
    5: 64,
    6: 80,
    7: 96,
    8: 112,
    9: 128,
    10: 160,
    11: 192,
    12: 224,
    13: 256,
    14: 320,
}


def _mp3_ms(data: bytes) -> int | None:
    off = 0
    if data.startswith(b"ID3") and len(data) >= 10:
        sz = data[6:10]
        off = 10 + ((sz[0] & 0x7F) << 21 | (sz[1] & 0x7F) << 14 | (sz[2] & 0x7F) << 7 | (sz[3] & 0x7F))
    while off + 4 <= len(data):
        if data[off] == 0xFF and (data[off + 1] & 0xE0) == 0xE0:
            kbps = _MP3_BITRATES.get(data[off + 2] >> 4)
            if kbps:
                return int((len(data) - off) * 8 / kbps)  # CBR 估算：bytes*8 / (kbps*1000) s → ms
            return None
        off += 1
    return None


def _ogg_ms(data: bytes) -> int | None:
    rate = None
    i = data.find(b"\x01vorbis")
    if i >= 0 and len(data) >= i + 16:
        rate = struct.unpack("<I", data[i + 12 : i + 16])[0]
    else:
        j = data.find(b"OpusHead")
        if j >= 0:
            rate = 48000
    last = data.rfind(b"OggS")
    if rate and last >= 0 and len(data) >= last + 14:
        granule = struct.unpack("<q", data[last + 6 : last + 14])[0]
        if granule > 0:
            return int(granule * 1000 / rate)
    return None


class SimpleAudioProbe:
    def probe(self, data: bytes) -> tuple[str, int | None]:
        mime = _audio_mime(data)
        if mime is None:
            raise DomainError(ErrorCode.E_MEDIA_UNSUPPORTED, "不支持这种音频格式", {"reason": "magic"})
        fn = {"audio/wav": _wav_ms, "audio/flac": _flac_ms, "audio/mpeg": _mp3_ms, "audio/ogg": _ogg_ms}[mime]
        try:
            ms = fn(data)
        except Exception as exc:  # noqa: BLE001 - 尽力而为
            logger.warning("audio duration probe failed (%s): %s", mime, exc)
            ms = None
        logger.debug("audio probe %s duration_ms=%s", mime, ms)
        return mime, ms


__all__ = ["PillowImageProbe", "SimpleAudioProbe"]
