"""真实 HTTP 检索适配边界：无网络副作用、凭据和来源验证。"""

import httpx
import pytest
from fireside_authoring.web_config import WebSearchConfig
from fireside_kernel.errors import DomainError, ProviderError
from fireside_llm.secrets import InMemorySecretsStore
from fireside_server.authoring_search import HttpWebSearch


async def test_wikipedia_returns_real_safe_sources_and_only_sends_query():
    seen = []

    def handle(req):
        seen.append(req)
        return httpx.Response(
            200,
            json={
                "query": {
                    "search": [{"title": "天空之城", "snippet": "<span class=searchmatch>天空</span> &amp; 城市"}]
                }
            },
        )

    search = HttpWebSearch(WebSearchConfig(), InMemorySecretsStore(), transport=httpx.MockTransport(handle))
    result = await search.search("天空之城")
    assert len(result) == 1 and result[0].kind == "web"
    assert result[0].url.startswith("https://zh.wikipedia.org/wiki/")
    assert result[0].excerpt == "天空 & 城市"
    assert seen[0].url.params["srsearch"] == "天空之城"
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
                        {"title": "资料", "url": "https://example.com/source", "description": "设定说明"},
                        {"title": "重复", "url": "https://example.com/source", "description": "重复设定"},
                        {"title": "危险链接", "url": "javascript:alert(1)", "description": "无效"},
                        {"title": "凭据链接", "url": "https://secret@example.com/source", "description": "无效"},
                    ]
                }
            },
        )

    search = HttpWebSearch(
        WebSearchConfig(provider="brave"),
        InMemorySecretsStore({"brave": "test-search-key"}),
        transport=httpx.MockTransport(handle),
    )
    result = await search.search("历史城市")
    assert len(result) == 1 and result[0].url == "https://example.com/source"


@pytest.mark.parametrize("config", [WebSearchConfig(provider="disabled"), WebSearchConfig(provider="brave")])
async def test_unavailable_search_does_not_fabricate_sources(config):
    search = HttpWebSearch(config, InMemorySecretsStore())
    assert not search.capabilities().available
    with pytest.raises(DomainError):
        await search.search("世界名称")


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
        await search.search("不存在的世界")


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
            await search.search("资料")
