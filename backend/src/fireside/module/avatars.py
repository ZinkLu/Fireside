"""Portable avatar file seam implemented by the media module."""

from __future__ import annotations

from typing import Protocol

from fireside.models.media import AvatarFile, MediaProvenanceKind


class AvatarFiles(Protocol):
    """Import and export portable avatar files."""

    async def read(self, ref: str) -> AvatarFile | None: ...
    async def save(self, file: AvatarFile, *, provenance: MediaProvenanceKind = "imported") -> str: ...
