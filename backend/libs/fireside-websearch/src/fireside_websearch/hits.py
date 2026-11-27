"""Search results reduced to plain text and safe links."""

from __future__ import annotations

from dataclasses import dataclass
from html.parser import HTMLParser
from typing import override
from urllib.parse import urlsplit


@dataclass(frozen=True, kw_only=True)
class SearchHit:
    """One result: a plain-text title and snippet, and an absolute http(s) URL without user information."""

    title: str
    url: str
    snippet: str


class _PlainText(HTMLParser):
    parts: list[str]

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts = []

    @override
    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def plain_text(markup: str) -> str:
    """Drop tags, decode character references and collapse whitespace, as in highlighted provider snippets."""
    parser = _PlainText()
    parser.feed(markup)
    return " ".join("".join(parser.parts).split())


def is_safe_link(url: str) -> bool:
    """Accept only absolute http(s) URLs that name a host and carry no user name or password."""
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    return parsed.scheme in ("http", "https") and bool(parsed.hostname) and not parsed.username and not parsed.password


def hit_from_markup(*, title: str, url: str, snippet: str) -> SearchHit:
    """Build a hit from provider fields that may contain HTML markup and character references."""
    return SearchHit(title=plain_text(title), url=url, snippet=plain_text(snippet))
