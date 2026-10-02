"""MediaPolicy：魔数判定 mime 白名单、大小上限（19-media.md §4.1）。纯函数，不信任上传声明。"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from fireside_kernel.errors import DomainError, ErrorCode

logger = logging.getLogger(__name__)

IMAGE_MIMES: frozenset[str] = frozenset({"image/png", "image/jpeg", "image/webp"})
AUDIO_MIMES: frozenset[str] = frozenset({"audio/mpeg", "audio/ogg", "audio/wav", "audio/flac"})
ALLOWED_MIMES: frozenset[str] = IMAGE_MIMES | AUDIO_MIMES

EXT_OF_MIME: dict[str, str] = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/webp": "webp",
    "audio/mpeg": "mp3",
    "audio/ogg": "ogg",
    "audio/wav": "wav",
    "audio/flac": "flac",
}

_MARKUP_MARKERS = (b"<svg", b"<?xml", b"<!doctype", b"<html", b"<head", b"<body", b"<script")


def sniff_mime(data: bytes) -> str | None:
    """按魔数判定；不在白名单 → None。"""
    head = data[:16]
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "audio/wav"
    if head.startswith(b"OggS"):
        return "audio/ogg"
    if head.startswith(b"fLaC"):
        return "audio/flac"
    if head.startswith(b"ID3"):
        return "audio/mpeg"
    if len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0 and (head[1] & 0x06) != 0:
        return "audio/mpeg"  # MPEG audio frame sync（layer 位非保留值）
    return None


def looks_like_markup(data: bytes) -> bool:
    """SVG / HTML / XML：脚本注入面，明确不收。"""
    head = data[:512].lstrip(b"\xef\xbb\xbf \t\r\n\x00").lower()
    return head.startswith(b"<") or any(head.startswith(m) for m in _MARKUP_MARKERS)


@dataclass(frozen=True)
class MediaPolicy:
    max_upload_bytes: int = 50 * 1024 * 1024

    def check_size(self, size: int) -> None:
        if size > self.max_upload_bytes:
            logger.warning("upload rejected: size=%d > limit=%d", size, self.max_upload_bytes)
            raise DomainError(
                ErrorCode.E_PAYLOAD_TOO_LARGE,
                "文件太大了",
                {"size_bytes": size, "limit_bytes": self.max_upload_bytes},
            )

    def check(self, data: bytes, *, declared_mime: str | None = None) -> str:
        """校验大小与 mime 白名单，返回魔数判定的 mime。"""
        self.check_size(len(data))
        if not data:
            raise DomainError(ErrorCode.E_MEDIA_UNSUPPORTED, "文件是空的", {"declared_mime": declared_mime})
        if looks_like_markup(data):
            logger.warning("upload rejected: markup content (declared=%s)", declared_mime)
            raise DomainError(
                ErrorCode.E_MEDIA_UNSUPPORTED,
                "不支持这种文件（SVG / 网页文件不收）",
                {"declared_mime": declared_mime, "reason": "markup"},
            )
        mime = sniff_mime(data)
        if mime is None:
            logger.warning("upload rejected: unknown magic (declared=%s) head=%r", declared_mime, data[:8])
            raise DomainError(
                ErrorCode.E_MEDIA_UNSUPPORTED,
                "不支持这种文件格式",
                {"declared_mime": declared_mime, "allowed": sorted(ALLOWED_MIMES)},
            )
        if declared_mime and declared_mime != mime:
            logger.info("declared mime %s differs from sniffed %s; trusting magic", declared_mime, mime)
        return mime


__all__ = [
    "ALLOWED_MIMES",
    "AUDIO_MIMES",
    "EXT_OF_MIME",
    "IMAGE_MIMES",
    "MediaPolicy",
    "looks_like_markup",
    "sniff_mime",
]
