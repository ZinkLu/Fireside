"""Author-requested web search: provider choice, credentials, availability, query rules and citations.

The HTTP calls to the search providers belong to the business-free ``fireside_websearch`` clients.
"""

from __future__ import annotations

import hashlib
import logging

from fireside_kernel.errors import ErrorCode, PreconditionFailed, ProviderError, ValidationError
from fireside_websearch import BraveSearch, SearchError, SearchHit, Transport, WikipediaSearch

from fireside.authoring.config import WebSearchConfig
from fireside.llm.secrets import SecretsStore
from fireside_models.authoring import Citation, SearchCapabilities

logger = logging.getLogger(__name__)
USER_AGENT = "Fireside/0.2 (world-authoring; user-requested-search)"


def _citation(hit: SearchHit) -> Citation | None:
    excerpt = hit.snippet[:1200]
    if not excerpt:
        return None
    return Citation(
        kind="web",
        id="web_" + hashlib.sha256(hit.url.encode()).hexdigest()[:20],
        label=hit.title[:200],
        url=hit.url,
        excerpt=excerpt,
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
        transport: Transport | None = None,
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

    def _client(self) -> BraveSearch | WikipediaSearch:
        if self.config.provider == "brave":
            return BraveSearch(
                self.secrets.get("brave") or "",
                user_agent=USER_AGENT,
                timeout_s=self.config.timeout_s,
                transport=self.transport,
            )
        return WikipediaSearch(
            self.config.language, user_agent=USER_AGENT, timeout_s=self.config.timeout_s, transport=self.transport
        )

    async def search(self, query: str) -> tuple[Citation, ...]:
        query = query.strip()
        if not query or len(query) > 300:
            raise ValidationError("Enter a search query between 1 and 300 characters")
        cap = self.capabilities()
        if not cap.available:
            raise PreconditionFailed(ErrorCode.E_VALIDATION, cap.reason or "Web search is unavailable")
        client = self._client()
        logger.info("authoring search provider=%s chars=%d", self.config.provider, len(query))
        try:
            hits = await client.search(query, count=self.config.max_results)
        except SearchError as exc:  # Its message carries no URL, query or key.
            logger.warning("authoring search failed provider=%s kind=%s detail=%s", self.config.provider, exc.kind, exc)
            raise ProviderError(
                ErrorCode.E_PROVIDER_UNAVAILABLE,
                "Web search failed. Retry or turn off web search.",
                provider=self.config.provider,
                reason="search_failed",
            ) from exc
        citations = _unique([_citation(hit) for hit in hits])
        if not citations:
            raise PreconditionFailed(
                ErrorCode.E_VALIDATION, "No sources found. Try a different query or disable web search."
            )
        logger.info("authoring search complete provider=%s results=%d", self.config.provider, len(citations))
        return citations
