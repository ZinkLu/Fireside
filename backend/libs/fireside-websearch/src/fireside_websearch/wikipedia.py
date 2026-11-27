"""Full-text search of one Wikipedia language edition through the MediaWiki Action API."""

from __future__ import annotations

import re
from urllib.parse import quote

from pydantic import BaseModel

from fireside_websearch.fetch import Transport, fetch_json
from fireside_websearch.hits import SearchHit, hit_from_markup

#: A language edition's subdomain, such as ``en``, ``zh`` or ``zh-min-nan``; nothing that could change the host.
_LANGUAGE = re.compile(r"[a-z]+(?:-[a-z]+)*")


class _Result(BaseModel):
    title: str
    snippet: str = ""


class _Query(BaseModel):
    search: list[_Result]


class _Response(BaseModel):
    query: _Query


class WikipediaSearch:
    """Articles of one language edition; requests and article links stay on ``https://<language>.wikipedia.org``."""

    def __init__(self, language: str, *, user_agent: str, timeout_s: float, transport: Transport | None = None) -> None:
        if not _LANGUAGE.fullmatch(language):
            raise ValueError(f"Not a Wikipedia language code: {language!r}")
        self.language = language
        self.user_agent = user_agent
        self.timeout_s = timeout_s
        self.transport = transport

    @property
    def origin(self) -> str:
        return f"https://{self.language}.wikipedia.org"

    def article_url(self, title: str) -> str:
        """The canonical article link: spaces become underscores and everything else is percent-encoded."""
        return f"{self.origin}/wiki/" + quote(title.replace(" ", "_"), safe="")

    async def search(self, query: str, *, count: int) -> tuple[SearchHit, ...]:
        """Return up to ``count`` articles with their highlighted snippets as plain text; raises ``SearchError``."""
        response = await fetch_json(
            f"{self.origin}/w/api.php",
            params={
                "action": "query",
                "format": "json",
                "list": "search",
                "srsearch": query,
                "srlimit": str(count),
                "srprop": "snippet",
            },
            headers={"Accept": "application/json", "User-Agent": self.user_agent},
            schema=_Response,
            timeout_s=self.timeout_s,
            transport=self.transport,
        )
        return tuple(
            hit_from_markup(title=item.title, url=self.article_url(item.title), snippet=item.snippet)
            for item in response.query.search[:count]
        )
