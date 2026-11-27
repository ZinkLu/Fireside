"""Bounded JSON GET requests and the error that every client raises."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

import httpx
from pydantic import BaseModel, ValidationError

#: The httpx transport a client sends through; tests pass ``httpx.MockTransport``. None means the network.
Transport = httpx.AsyncBaseTransport

#: Bodies longer than this are rejected while streaming instead of being parsed.
MAX_RESPONSE_BYTES = 1_000_000

FailureKind = Literal["invalid_request", "timeout", "transport", "status", "too_large", "malformed"]


class SearchError(Exception):
    """A search request failed or returned an unusable response.

    The message names the failure only. It never contains the request URL, the query or a credential, so callers may
    log it as is; the underlying httpx or Pydantic exception, which may contain the URL, is chained as the cause.
    """

    def __init__(self, kind: FailureKind, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.kind: FailureKind = kind
        #: The HTTP status code when ``kind`` is ``"status"``.
        self.status = status


async def fetch_json[M: BaseModel](
    url: str,
    *,
    params: Mapping[str, str],
    headers: Mapping[str, str],
    schema: type[M],
    timeout_s: float,
    transport: Transport | None,
) -> M:
    """GET ``url`` and parse the JSON body as ``schema``; every failure raises ``SearchError``.

    Redirects are not followed: any non-2xx response, a redirect included, is a ``status`` failure. The body is read
    in chunks and abandoned once it exceeds ``MAX_RESPONSE_BYTES``.
    """
    try:
        async with (
            httpx.AsyncClient(timeout=timeout_s, transport=transport, follow_redirects=False) as client,
            client.stream("GET", url, params=params, headers=headers) as response,
        ):
            if not response.is_success:
                raise SearchError("status", f"HTTP {response.status_code}", status=response.status_code)
            body = bytearray()
            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > MAX_RESPONSE_BYTES:
                    raise SearchError("too_large", f"Response body exceeds {MAX_RESPONSE_BYTES} bytes")
    except httpx.TimeoutException as exc:
        raise SearchError("timeout", type(exc).__name__) from exc
    except httpx.HTTPError as exc:
        raise SearchError("transport", type(exc).__name__) from exc
    except ValueError as exc:  # The query or a header value, such as an API key with a non-ASCII character.
        raise SearchError("invalid_request", "The request cannot be encoded") from exc
    try:
        return schema.model_validate_json(bytes(body))
    except ValidationError as exc:  # Not JSON, or JSON of another shape.
        raise SearchError("malformed", "Response body does not match the expected schema") from exc
