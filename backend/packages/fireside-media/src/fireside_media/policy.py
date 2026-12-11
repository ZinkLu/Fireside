"""Media admission policy and MIME checks."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from fireside_kernel.errors import DomainError, ErrorCode

from fireside_models.media import AUDIO_ROLES, IMAGE_ROLES, MEDIA_ROLES, MediaKind, MediaRole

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
    """Identify the media format from its bytes."""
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
        return "audio/mpeg"  # MPEG audio frame sync with a valid layer.
    return None


def looks_like_markup(data: bytes) -> bool:
    """Detect web markup in an uploaded file."""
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
                "File too large",
                {"size_bytes": size, "limit_bytes": self.max_upload_bytes},
            )

    def check(self, data: bytes, *, declared_mime: str | None = None) -> str:
        """Validate size, MIME and content policy."""
        self.check_size(len(data))
        if not data:
            raise DomainError(ErrorCode.E_MEDIA_UNSUPPORTED, "File is empty", {"declared_mime": declared_mime})
        if looks_like_markup(data):
            logger.warning("upload rejected: markup content (declared=%s)", declared_mime)
            raise DomainError(
                ErrorCode.E_MEDIA_UNSUPPORTED,
                "SVG and HTML uploads are unsupported",
                {"declared_mime": declared_mime, "reason": "markup"},
            )
        mime = sniff_mime(data)
        if mime is None:
            logger.warning("upload rejected: unknown magic (declared=%s) head=%r", declared_mime, data[:8])
            raise DomainError(
                ErrorCode.E_MEDIA_UNSUPPORTED,
                "Unsupported file format",
                {"declared_mime": declared_mime, "allowed": sorted(ALLOWED_MIMES)},
            )
        if declared_mime and declared_mime != mime:
            logger.info("declared mime %s differs from sniffed %s; trusting magic", declared_mime, mime)
        return mime


def kind_of_mime(mime: str) -> MediaKind:
    return "image" if mime.startswith("image/") else "audio"


def default_role(kind: MediaKind) -> MediaRole:
    return "other"


def check_role_for_kind(role: str, kind: MediaKind) -> None:
    from fireside_kernel.errors import ValidationError

    if role not in MEDIA_ROLES:
        raise ValidationError("Unknown media role", {"role": role, "allowed": sorted(MEDIA_ROLES)})
    allowed = IMAGE_ROLES if kind == "image" else AUDIO_ROLES
    if role not in allowed:
        raise ValidationError(
            "Role is invalid for this media kind", {"role": role, "kind": kind, "allowed": sorted(allowed)}
        )


__all__ = [
    "ALLOWED_MIMES",
    "AUDIO_MIMES",
    "EXT_OF_MIME",
    "IMAGE_MIMES",
    "MediaPolicy",
    "looks_like_markup",
    "sniff_mime",
    "kind_of_mime",
    "default_role",
    "check_role_for_kind",
]
