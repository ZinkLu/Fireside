"""Search provider credentials, HTTP requests and returned sources."""

import logging

import httpx
import pytest
from fireside_authoring.config import WebSearchConfig
from fireside_kernel.errors import DomainError, ErrorCode, ProviderError
from fireside_llm.secrets import InMemorySecretsStore
from fireside_bootstrap.web_search import HttpWebSearch


async def test_wikipedia_returns_real_safe_sources_and_only_sends_query():
    seen = []

    def handle(req):
        seen.append(req)
        return httpx.Response(
            200,
            json={
                "query": {
                    "search": [{"title": "City in the Sky", "snippet": "<span class=searchmatch>Sky</span> &amp; City"}]
                }
            },
        )

    search = HttpWebSearch(WebSearchConfig(), InMemorySecretsStore(), transport=httpx.MockTransport(handle))
    result = await search.search("City in the Sky")
    assert len(result) == 1 and result[0].kind == "web"
    assert result[0].url.startswith("https://zh.wikipedia.org/wiki/")
    assert result[0].excerpt == "Sky & City"
    assert seen[0].url.params["srsearch"] == "City in the Sky"
    assert seen[0].content == b""
    assert "X-Subscription-Token" not in seen[0].headers


async def test_brave_secret_only_goes_to_fixed_provider_and_duplicates_filtered():
    def handle(req):
        assert req.url.host == "api.search.brave.com"
        assert req.headers["X-Subscription-Token"] == "test-search-key"
        return httpx.Response(
            200,
            json={
                "web": {
                    "results": [
                        {"title": "Reference", "url": "https://example.com/source", "description": "Setting details"},
                        {"title": "Duplicate", "url": "https://example.com/source", "description": "Duplicate setting"},
                        {"title": "Unsafe link", "url": "javascript:alert(1)", "description": "Invalid"},
                        {
                            "title": "Credentialed link",
                            "url": "https://secret@example.com/source",
                            "description": "Invalid",
                        },
                    ]
                }
            },
        )

    search = HttpWebSearch(
        WebSearchConfig(provider="brave"),
        InMemorySecretsStore({"brave": "test-search-key"}),
        transport=httpx.MockTransport(handle),
    )
    result = await search.search("Historic cities")
    assert len(result) == 1 and result[0].url == "https://example.com/source"


@pytest.mark.parametrize("config", [WebSearchConfig(provider="disabled"), WebSearchConfig(provider="brave")])
async def test_unavailable_search_does_not_fabricate_sources(config):
    search = HttpWebSearch(config, InMemorySecretsStore())
    assert not search.capabilities().available
    with pytest.raises(DomainError):
        await search.search("World name")


@pytest.mark.parametrize("query", ["", " ", "x" * 301])
async def test_search_rejects_empty_or_document_sized_queries(query):
    with pytest.raises(DomainError):
        await HttpWebSearch(WebSearchConfig(), InMemorySecretsStore()).search(query)


@pytest.mark.parametrize("payload", [{"query": {"search": []}}, {"unexpected": "invalid"}])
async def test_empty_or_malformed_search_is_explicit_failure(payload):
    search = HttpWebSearch(
        WebSearchConfig(),
        InMemorySecretsStore(),
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json=payload)),
    )
    with pytest.raises(DomainError):
        await search.search("Unknown world")


async def test_network_failure_and_oversized_response_fail_cleanly():
    for response in [
        httpx.Response(429),
        httpx.Response(200, content=b"x" * 1_000_001),
        httpx.Response(302, headers={"Location": "http://localhost/"}),
    ]:
        search = HttpWebSearch(
            WebSearchConfig(), InMemorySecretsStore(), transport=httpx.MockTransport(lambda req: response)
        )
        with pytest.raises(ProviderError):
            await search.search("Reference")


async def test_a_key_that_cannot_be_sent_is_a_search_failure():
    search = HttpWebSearch(
        WebSearchConfig(provider="brave"),
        InMemorySecretsStore({"brave": "pasted-key\u2019"}),
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"web": {"results": []}})),
    )
    with pytest.raises(ProviderError) as caught:
        await search.search("Reference")
    assert caught.value.details == {"provider": "brave", "reason": "search_failed"}


async def test_requests_identify_fireside_and_follow_the_search_configuration():
    seen = []

    def handle(req):
        seen.append(req)
        return httpx.Response(200, json={"query": {"search": [{"title": "Sky", "snippet": "City"}]}})

    config = WebSearchConfig(language="en", max_results=3, timeout_s=7)
    await HttpWebSearch(config, InMemorySecretsStore(), transport=httpx.MockTransport(handle)).search("  Sky  ")
    (req,) = seen
    assert req.url.host == "en.wikipedia.org"
    assert (req.url.params["srsearch"], req.url.params["srlimit"]) == ("Sky", "3")
    assert req.headers["User-Agent"] == "Fireside/0.2 (world-authoring; user-requested-search)"
    assert req.extensions["timeout"] == {"connect": 7, "read": 7, "write": 7, "pool": 7}


async def test_citations_keep_their_ids_and_length_limits_and_need_an_excerpt():
    results = [
        {"title": "T" * 300, "url": "https://example.com/source", "description": "word " * 400},
        {"title": "Markup only", "url": "https://example.com/empty", "description": "<b> </b>"},
    ]
    search = HttpWebSearch(
        WebSearchConfig(provider="brave"),
        InMemorySecretsStore({"brave": "test-search-key"}),
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"web": {"results": results}})),
    )
    (citation,) = await search.search("Sources")
    assert citation.kind == "web" and citation.url == "https://example.com/source"
    assert citation.id == "web_190b4acf8d15748fe80e"
    assert citation.label == "T" * 200 and len(citation.excerpt) == 1200


async def test_failures_keep_their_public_error_and_log_neither_query_nor_key(caplog):
    caplog.set_level(logging.DEBUG)
    search = HttpWebSearch(
        WebSearchConfig(provider="brave"),
        InMemorySecretsStore({"brave": "test-search-key"}),
        transport=httpx.MockTransport(lambda req: httpx.Response(401)),
    )
    with pytest.raises(ProviderError) as caught:
        await search.search("confidential plot twist")
    error = caught.value
    assert (error.code, error.message) == (
        ErrorCode.E_PROVIDER_UNAVAILABLE,
        "Web search failed. Retry or turn off web search.",
    )
    assert error.details == {"provider": "brave", "reason": "search_failed"}
    ours = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("fireside"))
    assert "authoring search failed provider=brave kind=status detail=HTTP 401" in ours
    assert "confidential" not in ours and "test-search-key" not in ours
