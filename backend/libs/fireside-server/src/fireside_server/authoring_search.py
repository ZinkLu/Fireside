"""External search adapters for the authoring assistant."""

from __future__ import annotations

import hashlib
import logging
from html.parser import HTMLParser
from typing import override
from urllib.parse import quote, urlsplit

import httpx
from fireside_authoring.domain.model import Citation, SearchCapabilities
from fireside_authoring.web_config import WebSearchConfig
from fireside_kernel.errors import ErrorCode, PreconditionFailed, ProviderError, ValidationError
from fireside_llm.secrets import SecretsStore
from pydantic import BaseModel, Field
from pydantic import ValidationError as SchemaError

logger = logging.getLogger(__name__)
MAX_RESPONSE_BYTES = 1_000_000


class _BraveResult(BaseModel):
    title: str
    url: str
    description: str | None = None


class _BraveWeb(BaseModel):
    results: list[_BraveResult] = Field(default_factory=list)


class _BraveResponse(BaseModel):
    web: _BraveWeb = Field(default_factory=_BraveWeb)


class _WikiResult(BaseModel):
    title: str
    snippet: str = ""


class _WikiQuery(BaseModel):
    search: list[_WikiResult]


class _WikiResponse(BaseModel):
    query: _WikiQuery


class _PlainText(HTMLParser):
    parts: list[str]

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts = []

    @override
    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def _plain(text: str) -> str:
    parser = _PlainText()
    parser.feed(text)
    return " ".join("".join(parser.parts).split())


def _citation(title: str, url: str, excerpt: str) -> Citation | None:
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        return None
    body = _plain(excerpt)[:1200]
    if not body:
        return None
    return Citation(
        kind="web",
        id="web_" + hashlib.sha256(url.encode()).hexdigest()[:20],
        label=_plain(title)[:200],
        url=url,
        excerpt=body,
    )


def _unique(candidates: list[Citation | None]) -> tuple[Citation, ...]:
    seen: set[str] = set()
    citations: list[Citation] = []
    for item in candidates:
        if item is not None and item.id not in seen:
            seen.add(item.id)
            citations.append(item)
    return tuple(citations)


class HttpWebSearch:
    """Search using only the separately entered query."""

    def __init__(
        self,
        config: WebSearchConfig,
        secrets: SecretsStore,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.config = config
        self.secrets = secrets
        self.transport = transport

    def capabilities(self) -> SearchCapabilities:
        provider = self.config.provider
        if provider == "disabled":
            return SearchCapabilities(
                provider=provider, available=False, label="Web search", reason="Web search is disabled"
            )
        if provider == "brave":
            ready = self.secrets.has("brave")
            return SearchCapabilities(
                provider=provider,
                available=ready,
                label="Brave Search",
                reason=None if ready else "Set FIRESIDE_PROVIDER_BRAVE_KEY or add a brave key to secrets.yaml",
            )
        return SearchCapabilities(provider=provider, available=True, label="Wikipedia search")

    async def search(self, query: str) -> tuple[Citation, ...]:
        query = query.strip()
        if not query or len(query) > 300:
            raise ValidationError("Enter a search query between 1 and 300 characters")
        cap = self.capabilities()
        if not cap.available:
            raise PreconditionFailed(ErrorCode.E_VALIDATION, cap.reason or "Web search is unavailable")
        headers = {"Accept": "application/json", "User-Agent": "Fireside/0.2 (world-authoring; user-requested-search)"}
        if self.config.provider == "brave":
            url = "https://api.search.brave.com/res/v1/web/search"
            headers["X-Subscription-Token"] = self.secrets.get("brave") or ""
            params = {"q": query, "count": str(self.config.max_results)}
        else:
            url = f"https://{self.config.language}.wikipedia.org/w/api.php"
            params = {
                "action": "query",
                "format": "json",
                "list": "search",
                "srsearch": query,
                "srlimit": str(self.config.max_results),
                "srprop": "snippet",
            }
        logger.info("authoring search provider=%s chars=%d", self.config.provider, len(query))
        try:
            async with (
                httpx.AsyncClient(
                    timeout=self.config.timeout_s,
                    transport=self.transport,
                    follow_redirects=False,
                ) as client,
                client.stream("GET", url, params=params, headers=headers) as response,
            ):
                response.raise_for_status()
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > MAX_RESPONSE_BYTES:
                        raise ValueError("search response too large")
            if self.config.provider == "brave":
                result = _BraveResponse.model_validate_json(bytes(data))
                candidates = [
                    _citation(item.title, item.url, item.description or "")
                    for item in result.web.results[: self.config.max_results]
                ]
            else:
                wiki = _WikiResponse.model_validate_json(bytes(data))
                candidates = [
                    _citation(
                        item.title,
                        f"https://{self.config.language}.wikipedia.org/wiki/"
                        + quote(item.title.replace(" ", "_"), safe=""),
                        item.snippet,
                    )
                    for item in wiki.query.search[: self.config.max_results]
                ]
        except (httpx.HTTPError, SchemaError, ValueError) as exc:
            logger.warning("authoring search failed provider=%s kind=%s", self.config.provider, type(exc).__name__)
            raise ProviderError(
                ErrorCode.E_PROVIDER_UNAVAILABLE,
                "Web search failed. Retry or turn off web search.",
                provider=self.config.provider,
                reason="search_failed",
            ) from exc
        citations = _unique(candidates)
        if not citations:
            raise PreconditionFailed(
                ErrorCode.E_VALIDATION, "No sources found. Try a different query or disable web search."
            )
        logger.info("authoring search complete provider=%s results=%d", self.config.provider, len(citations))
        return tuple(citations)
