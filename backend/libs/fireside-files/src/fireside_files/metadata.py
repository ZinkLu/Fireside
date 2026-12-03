"""Remove metadata from PNG and WebP files without touching their pixel data.

Both formats are chunk containers, so metadata is removed by dropping whole chunks. The image data chunks are
copied byte for byte: nothing is decoded or re-encoded, and the result is never larger than the input.
"""

from __future__ import annotations

import logging
import struct

from fireside_kernel.errors import DomainError, ErrorCode

logger = logging.getLogger(__name__)

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

#: Ancillary PNG chunks that change how the image is displayed: transparency, colour space, significant bits,
#: background, physical size and animation (APNG). Every other ancillary chunk is dropped, which covers the text
#: chunks (tEXt, zTXt, iTXt), EXIF (eXIf), the modification time (tIME) and private chunks such as embedded
#: provenance manifests. Critical chunks are always kept.
_PNG_DISPLAY_CHUNKS = frozenset(
    {
        b"tRNS",
        b"gAMA",
        b"cHRM",
        b"sRGB",
        b"iCCP",
        b"cICP",
        b"mDCV",
        b"mDCv",
        b"cLLI",
        b"cLLi",
        b"sBIT",
        b"bKGD",
        b"pHYs",
        b"acTL",
        b"fcTL",
        b"fdAT",
    }
)

#: WebP chunks that carry the image: the extended header, colour profile, animation, alpha and the bitstreams.
#: Every other chunk is dropped, which covers EXIF, "XMP " and unknown chunks.
_WEBP_IMAGE_CHUNKS = frozenset({b"VP8X", b"ICCP", b"ANIM", b"ANMF", b"ALPH", b"VP8 ", b"VP8L"})
_VP8X_EXIF_FLAG = 0x08
_VP8X_XMP_FLAG = 0x04


def _unreadable(fmt: str) -> DomainError:
    logger.warning("%s container is malformed", fmt)
    return DomainError(ErrorCode.E_MEDIA_UNSUPPORTED, "Could not read the image", {"reason": "decode"})


def is_png(data: bytes) -> bool:
    return data.startswith(PNG_SIGNATURE)


def is_webp(data: bytes) -> bool:
    return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"


def strip_png_metadata(data: bytes) -> bytes:
    """Drop the PNG chunks that do not affect display, and anything after IEND."""
    if not is_png(data):
        raise _unreadable("PNG")
    kept = [PNG_SIGNATURE]
    dropped: list[str] = []
    pos = len(PNG_SIGNATURE)
    while True:
        if pos + 12 > len(data):
            raise _unreadable("PNG")
        length, kind = struct.unpack_from(">I4s", data, pos)
        end = pos + 12 + length
        if length > 0x7FFFFFFF or end > len(data) or not kind.isalpha():
            raise _unreadable("PNG")
        # Bit 5 of the first byte is clear for critical chunks (an uppercase first letter).
        if not kind[0] & 0x20 or kind in _PNG_DISPLAY_CHUNKS:
            kept.append(data[pos:end])
        else:
            dropped.append(kind.decode("ascii"))
        pos = end
        if kind == b"IEND":
            break
    if not dropped and pos == len(data):
        return data
    out = b"".join(kept)
    logger.debug("png metadata stripped chunks=%s trailing=%d", dropped, len(data) - pos)
    return out


def strip_webp_metadata(data: bytes) -> bytes:
    """Drop the WebP chunks that do not carry the image and clear the matching VP8X flags."""
    if not is_webp(data):
        raise _unreadable("WebP")
    end = 8 + struct.unpack_from("<I", data, 4)[0]
    if end > len(data) or end < 12:
        raise _unreadable("WebP")
    kept: list[bytes] = []
    dropped: list[str] = []
    pos = 12
    while pos < end:
        if pos + 8 > end:
            raise _unreadable("WebP")
        fourcc, size = struct.unpack_from("<4sI", data, pos)
        stop = pos + 8 + size
        if stop > end:
            raise _unreadable("WebP")
        if fourcc in _WEBP_IMAGE_CHUNKS:
            # RIFF pads odd-sized chunks to an even length; a missing pad byte on the last chunk is restored.
            kept.append(data[pos:stop] + (b"\x00" if size % 2 else b""))
        else:
            dropped.append(fourcc.decode("latin-1"))
        pos = stop + size % 2
    if not kept:
        raise _unreadable("WebP")
    header = kept[0]
    if header[:4] == b"VP8X" and len(header) >= 9:
        # The first payload byte of VP8X holds the feature flags; EXIF and XMP must match the chunks present.
        kept[0] = header[:8] + bytes([header[8] & ~(_VP8X_EXIF_FLAG | _VP8X_XMP_FLAG)]) + header[9:]
    body = b"".join(kept)
    out = b"RIFF" + struct.pack("<I", 4 + len(body)) + b"WEBP" + body
    if out != data:
        logger.debug("webp metadata stripped chunks=%s trailing=%d", dropped, len(data) - end)
    return out


__all__ = ["PNG_SIGNATURE", "is_png", "is_webp", "strip_png_metadata", "strip_webp_metadata"]
