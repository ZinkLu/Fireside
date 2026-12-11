"""Authoring persistence and search ports."""

from typing import Protocol

from fireside_models.authoring import (
    Citation,
    SearchCapabilities,
)


class WebSearch(Protocol):
    """Explicit external search query supplied by the author."""

    def capabilities(self) -> SearchCapabilities: ...
    async def search(self, query: str) -> tuple[Citation, ...]: ...
