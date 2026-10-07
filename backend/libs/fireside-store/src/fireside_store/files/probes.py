"""图像 / 音频探测（``fireside_media.domain.ports.ImageProbe`` / ``AudioProbe`` 的实现）。

- ``PillowImageProbe``：尺寸、缩略图（WebP）、去 EXIF / XMP / GPS（重新编码，保持方向）。
- ``SimpleAudioProbe``：mime 按魔数；时长 wav 用标准库 ``wave``，flac / mp3 / ogg 尽力而为。
"""

from __future__ import annotations

import io
import logging
import struct
import wave
from fractions import Fraction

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


_MP3_BITRATES = (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320)
_MP3_LOW_BITRATES = (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160)


def _mp3_tag_size(data: bytes, off: int) -> int | None:
    """仅跳过帧边界上的完整 ID3 标签；None 表示标签损坏。"""
    if data[off : off + 3] == b"TAG":
        return 128 if off + 128 <= len(data) else None
    if data[off : off + 3] != b"ID3":
        return 0
    header = data[off : off + 10]
    if len(header) != 10:
        return None
    version, revision, flags = header[3:6]
    allowed_flags = {2: 0xC0, 3: 0xE0, 4: 0xF0}.get(version)
    if allowed_flags is None or revision == 255 or flags & ~allowed_flags or any(b & 0x80 for b in header[6:]):
        return None
    size = 10
    for i, byte in enumerate(header[6:]):
        size += byte << (7 * (3 - i))
    footer_size = 10 if version == 4 and flags & 0x10 else 0
    if off + size + footer_size > len(data):
        return None
    if footer_size and data[off + size : off + size + 10] != b"3DI" + header[3:]:
        return None
    return size + footer_size


def _mp3_frame(data: bytes, off: int) -> tuple[int, int, int, int] | None:
    """返回 Layer III 的 (帧字节数, 采样率, 样本数, Xing 偏移)。不解码音频。"""
    if off + 4 > len(data):
        return None
    h = int.from_bytes(data[off : off + 4], "big")
    version, layer = (h >> 19) & 3, (h >> 17) & 3
    bitrate_index, rate_index = (h >> 12) & 15, (h >> 10) & 3
    if h >> 21 != 0x7FF or version == 1 or layer != 1 or bitrate_index in (0, 15) or rate_index == 3:
        return None  # 包括无法从单帧确定长度的 free-format
    rate = (44100, 48000, 32000)[rate_index] // {3: 1, 2: 2, 0: 4}[version]
    samples = 1152 if version == 3 else 576
    kbps = (_MP3_BITRATES if version == 3 else _MP3_LOW_BITRATES)[bitrate_index]
    size = samples * kbps * 125 // rate + ((h >> 9) & 1)
    mono = (h >> 6) & 3 == 3
    side_size = (17 if mono else 32) if version == 3 else (9 if mono else 17)
    if size < 4 + side_size + (0 if (h >> 16) & 1 else 2) or off + size > len(data):
        return None
    return size, rate, samples, 4 + side_size


def _mp3_info_frame(frame: bytes, xing_offset: int) -> bool | None:
    """信息帧不播放；只识别规定偏移，且检查字段完整性，不信任总帧数。"""
    if frame[xing_offset : xing_offset + 4] in (b"Xing", b"Info"):
        if len(frame) < xing_offset + 8:
            return None
        flags = int.from_bytes(frame[xing_offset + 4 : xing_offset + 8], "big")
        size = 8 + sum(length for bit, length in ((1, 4), (2, 4), (4, 100), (8, 4)) if flags & bit)
        return None if flags & ~15 or xing_offset + size > len(frame) else True
    if frame[36:40] == b"VBRI":
        if len(frame) < 62 or frame[40:42] != b"\x00\x01":
            return None
        entries, entry_size = int.from_bytes(frame[54:56], "big"), int.from_bytes(frame[58:60], "big")
        return None if entry_size not in (1, 2, 3, 4) or 62 + entries * entry_size > len(frame) else True
    return False


def _mp3_ms(data: bytes) -> int | None:
    """完整帧流的编码时长（CBR / VBR / 拼接流），不扣 gapless 延迟与填充。

    首个 Xing 的总帧数不代表整个拼接文件；按首帧码率估算也不适用于 VBR。
    帧布局参照 FFmpeg libavformat/mp3dec.c 与 Mutagen mp3/MPEGFrame。
    遇到坏帧、截断或不认识的尾部直接保留未知，不重新同步后报一个偏短的时长。
    """
    off = 0
    samples_by_rate: dict[int, int] = {}
    audio_frames = 0
    while off < len(data):
        tag_size = _mp3_tag_size(data, off)
        if tag_size is None:
            return None
        if tag_size:
            off += tag_size
            continue
        parsed = _mp3_frame(data, off)
        if parsed is None:
            return None
        size, rate, samples, xing_offset = parsed
        info = _mp3_info_frame(data[off : off + size], xing_offset)
        if info is None:
            return None
        if not info:
            audio_frames += 1
            samples_by_rate[rate] = samples_by_rate.get(rate, 0) + samples
        off += size
    if audio_frames < 2:
        return None
    return int(sum(Fraction(samples * 1000, rate) for rate, samples in samples_by_rate.items()))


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
