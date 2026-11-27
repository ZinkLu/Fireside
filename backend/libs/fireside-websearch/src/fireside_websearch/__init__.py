"""Web search API clients: Brave Search and Wikipedia, with bounded responses and plain-text results."""

from fireside_websearch.brave import BraveSearch
from fireside_websearch.fetch import MAX_RESPONSE_BYTES, FailureKind, SearchError, Transport
from fireside_websearch.hits import SearchHit, is_safe_link, plain_text
from fireside_websearch.wikipedia import WikipediaSearch

__all__ = [
    "MAX_RESPONSE_BYTES",
    "BraveSearch",
    "FailureKind",
    "SearchError",
    "SearchHit",
    "Transport",
    "WikipediaSearch",
    "is_safe_link",
    "plain_text",
]
