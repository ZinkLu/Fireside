"""Brave Search and Wikipedia clients: request shape, response limits, failures and result hygiene, all offline."""

import httpx
import pytest
from fireside_websearch import (
    MAX_RESPONSE_BYTES,
    BraveSearch,
    SearchError,
    SearchHit,
    WikipediaSearch,
    is_safe_link,
    plain_text,
)

USER_AGENT = "ExampleBot/1.0 (+https://example.org/bot)"
TOKEN = "brave-token-123456"


def brave(handler) -> BraveSearch:
    return BraveSearch(TOKEN, user_agent=USER_AGENT, timeout_s=15, transport=httpx.MockTransport(handler))


def wikipedia(handler, language: str = "zh") -> WikipediaSearch:
    return WikipediaSearch(language, user_agent=USER_AGENT, timeout_s=15, transport=httpx.MockTransport(handler))


async def test_brave_sends_the_query_and_token_to_its_fixed_endpoint():
    seen = []

    def handle(request):
        seen.append(request)
        results = [
            {
                "title": "<strong>Lighthouse</strong> &amp; harbor",
                "url": "https://example.com/a",
                "description": "A <strong>tall</strong>\n  tower",
            },
            {"title": "No description", "url": "https://example.com/b"},
        ]
        return httpx.Response(200, json={"web": {"results": results}})

    client = BraveSearch(TOKEN, user_agent=USER_AGENT, timeout_s=7.5, transport=httpx.MockTransport(handle))
    hits = await client.search("lighthouse history", count=3)

    assert hits == (
        SearchHit(title="Lighthouse & harbor", url="https://example.com/a", snippet="A tall tower"),
        SearchHit(title="No description", url="https://example.com/b", snippet=""),
    )
    (request,) = seen
    assert request.method == "GET" and request.content == b""
    assert (request.url.scheme, request.url.host, request.url.path) == (
        "https",
        "api.search.brave.com",
        "/res/v1/web/search",
    )
    assert list(request.url.params.multi_items()) == [("q", "lighthouse history"), ("count", "3")]
    assert request.headers["X-Subscription-Token"] == TOKEN
    assert request.headers["Accept"] == "application/json"
    assert request.headers["User-Agent"] == USER_AGENT
    assert request.extensions["timeout"] == {"connect": 7.5, "read": 7.5, "write": 7.5, "pool": 7.5}


async def test_brave_keeps_only_safe_links_among_the_first_count_results():
    results = [
        {"title": "Script", "url": "javascript:alert(1)", "description": "x"},
        {"title": "Password", "url": "https://user:pw@example.com/", "description": "x"},
        {"title": "User name", "url": "https://secret@example.com/source", "description": "x"},
        {"title": "Relative", "url": "/relative/path", "description": "x"},
        {"title": "Kept", "url": "http://example.com/kept", "description": "x"},
        {"title": "Beyond count", "url": "https://example.com/late", "description": "x"},
    ]
    hits = await brave(lambda request: httpx.Response(200, json={"web": {"results": results}})).search("q", count=5)
    assert [hit.url for hit in hits] == ["http://example.com/kept"]


async def test_brave_response_without_web_results_has_no_hits():
    hits = await brave(lambda request: httpx.Response(200, json={"query": {"original": "q"}})).search("q", count=5)
    assert hits == ()


async def test_wikipedia_searches_one_language_edition_and_links_its_articles():
    seen = []

    def handle(request):
        seen.append(request)
        results = [
            {
                "title": "C++ (programming language)",
                "snippet": '<span class="searchmatch">C++</span> is a &quot;language&quot;',
            },
            {"title": "Café de Flore"},
            {"title": "Beyond count", "snippet": "x"},
        ]
        return httpx.Response(200, json={"query": {"search": results}})

    hits = await wikipedia(handle, language="en").search("C++", count=2)

    assert hits == (
        SearchHit(
            title="C++ (programming language)",
            url="https://en.wikipedia.org/wiki/C%2B%2B_%28programming_language%29",
            snippet='C++ is a "language"',
        ),
        SearchHit(title="Café de Flore", url="https://en.wikipedia.org/wiki/Caf%C3%A9_de_Flore", snippet=""),
    )
    (request,) = seen
    assert request.method == "GET" and request.content == b""
    assert (request.url.scheme, request.url.host, request.url.path) == ("https", "en.wikipedia.org", "/w/api.php")
    assert list(request.url.params.multi_items()) == [
        ("action", "query"),
        ("format", "json"),
        ("list", "search"),
        ("srsearch", "C++"),
        ("srlimit", "2"),
        ("srprop", "snippet"),
    ]
    assert request.headers["User-Agent"] == USER_AGENT and request.headers["Accept"] == "application/json"
    assert "X-Subscription-Token" not in request.headers


@pytest.mark.parametrize("language", ["en", "zh", "simple", "zh-min-nan"])
def test_wikipedia_accepts_language_edition_codes(language):
    assert WikipediaSearch(language, user_agent=USER_AGENT, timeout_s=15).origin == f"https://{language}.wikipedia.org"


@pytest.mark.parametrize(
    "language", ["", "EN", "en.example.com", "example.com/", "en@example.com", "en:8443", "-en", "en-", "e n"]
)
def test_wikipedia_rejects_codes_that_could_leave_wikipedia(language):
    with pytest.raises(ValueError):
        WikipediaSearch(language, user_agent=USER_AGENT, timeout_s=15)


@pytest.mark.parametrize("client", [brave, wikipedia])
@pytest.mark.parametrize(
    ("response", "kind", "status"),
    [
        (lambda: httpx.Response(429), "status", 429),
        (lambda: httpx.Response(503), "status", 503),
        (lambda: httpx.Response(302, headers={"Location": "http://localhost/"}), "status", 302),
        (lambda: httpx.Response(200, content=b"x" * (MAX_RESPONSE_BYTES + 1)), "too_large", None),
        (lambda: httpx.Response(200, content=b"<html>not json</html>"), "malformed", None),
        (lambda: httpx.Response(200, json=[{"unexpected": "shape"}]), "malformed", None),
    ],
)
async def test_failures_raise_search_errors_that_reveal_no_request_details(client, response, kind, status):
    redirected = []

    def handle(request):
        if request.url.host == "localhost":
            redirected.append(request)
        return response()

    with pytest.raises(SearchError) as caught:
        await client(handle).search("private query", count=5)
    assert (caught.value.kind, caught.value.status) == (kind, status)
    message = str(caught.value)
    assert "private" not in message and TOKEN not in message and "://" not in message
    assert redirected == []


async def test_wikipedia_payload_without_results_is_malformed():
    with pytest.raises(SearchError) as caught:
        await wikipedia(lambda request: httpx.Response(200, json={"unexpected": "invalid"})).search("q", count=5)
    assert caught.value.kind == "malformed"


@pytest.mark.parametrize(
    ("error", "kind"),
    [(httpx.ReadTimeout, "timeout"), (httpx.ConnectTimeout, "timeout"), (httpx.ConnectError, "transport")],
)
async def test_timeouts_and_network_errors_raise_search_errors(error, kind):
    def handle(request):
        raise error("boom", request=request)

    with pytest.raises(SearchError) as caught:
        await brave(handle).search("q", count=1)
    assert caught.value.kind == kind and caught.value.status is None
    assert isinstance(caught.value.__cause__, error)


async def test_values_that_cannot_be_encoded_raise_search_errors_before_sending():
    sent = []

    def handle(request):
        sent.append(request)
        return httpx.Response(200, json={"web": {"results": []}})

    key = "pasted-key\u2019"  # A typographic apostrophe cannot travel in an HTTP header.
    client = BraveSearch(key, user_agent=USER_AGENT, timeout_s=15, transport=httpx.MockTransport(handle))
    with pytest.raises(SearchError) as caught:
        await client.search("q", count=1)
    assert (caught.value.kind, caught.value.status) == ("invalid_request", None)
    assert key not in str(caught.value)
    with pytest.raises(SearchError) as caught:
        await wikipedia(handle).search("lone surrogate \ud800", count=1)
    assert caught.value.kind == "invalid_request"
    assert sent == []


async def test_a_body_at_the_size_limit_is_parsed():
    body = b'{"web": {"results": []}}'
    padded = body + b" " * (MAX_RESPONSE_BYTES - len(body))
    assert len(padded) == MAX_RESPONSE_BYTES
    assert await brave(lambda request: httpx.Response(200, content=padded)).search("q", count=1) == ()


async def test_an_oversized_body_is_abandoned_while_streaming():
    chunk = b"x" * 65536
    pulled = 0

    async def body():
        nonlocal pulled
        for _ in range(64):  # 4 MiB on offer
            pulled += 1
            yield chunk

    with pytest.raises(SearchError) as caught:
        await brave(lambda request: httpx.Response(200, content=body())).search("q", count=1)
    assert caught.value.kind == "too_large"
    assert pulled == MAX_RESPONSE_BYTES // len(chunk) + 1


def test_plain_text_strips_markup_and_collapses_whitespace():
    assert plain_text('<span class="searchmatch">Sky</span> &amp;\n  City') == "Sky & City"
    assert plain_text("<b></b>  ") == ""


@pytest.mark.parametrize(
    ("url", "safe"),
    [
        ("https://example.com/a", True),
        ("http://example.com", True),
        ("javascript:alert(1)", False),
        ("ftp://example.com/file", False),
        ("https:///no-host", False),
        ("//example.com/no-scheme", False),
        ("https://user@example.com/", False),
        ("https://user:pw@example.com/", False),
        ("http://[::1", False),
    ],
)
def test_only_absolute_http_links_without_credentials_are_safe(url, safe):
    assert is_safe_link(url) is safe
