"""The Brave Search web search API."""

from __future__ import annotations

from pydantic import BaseModel, Field

from fireside_websearch.fetch import Transport, fetch_json
from fireside_websearch.hits import SearchHit, hit_from_markup, is_safe_link

ENDPOINT = "https://api.search.brave.com/res/v1/web/search"


class _Result(BaseModel):
    title: str
    url: str
    description: str | None = None


class _Web(BaseModel):
    results: list[_Result] = Field(default_factory=list)


class _Response(BaseModel):
    web: _Web = Field(default_factory=_Web)


class BraveSearch:
    """Web results from Brave Search. The subscription token is sent only to the fixed ``ENDPOINT``."""

    def __init__(self, api_key: str, *, user_agent: str, timeout_s: float, transport: Transport | None = None) -> None:
        self._api_key = api_key
        self.user_agent = user_agent
        self.timeout_s = timeout_s
        self.transport = transport

    async def search(self, query: str, *, count: int) -> tuple[SearchHit, ...]:
        """Return up to ``count`` results, dropping those whose link is not safe; raises ``SearchError``."""
        response = await fetch_json(
            ENDPOINT,
            params={"q": query, "count": str(count)},
            headers={
                "Accept": "application/json",
                "User-Agent": self.user_agent,
                "X-Subscription-Token": self._api_key,
            },
            schema=_Response,
            timeout_s=self.timeout_s,
            transport=self.transport,
        )
        return tuple(
            hit_from_markup(title=item.title, url=item.url, snippet=item.description or "")
            for item in response.web.results[:count]
            if is_safe_link(item.url)
        )
