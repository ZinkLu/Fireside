"""Shared HTTP clients under the provider SDKs: one connection pool per endpoint and credential.

A model call does not build and tear down a client of its own. Every call to a provider's endpoint, with the same base
URL, API key and transport, reuses one client on the running event loop, so its connections stay open from one call to
the next. A changed key, base URL or transport gets a new client at once; the old one is no longer handed out and closes
once every request it may still carry has had its full timeout to end. Closing the pool closes every client it still
holds.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
from dataclasses import dataclass
from typing import Any

import httpx
import httpx2

from fireside_llmkit.http import raise_for_status, transport_failure
from fireside_llmkit.sdk import async_http_client

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Endpoint:
    """Where a provider's requests go and with which credential, which the pool keeps only as a digest."""

    provider: str
    base_url: str | None
    key_digest: str

    @classmethod
    def of(cls, provider: str, base_url: str | None, api_key: str | None) -> Endpoint:
        digest = hashlib.sha256(api_key.encode()).hexdigest() if api_key else ""
        return cls(provider=provider, base_url=base_url or None, key_digest=digest)


@dataclass(frozen=True)
class PooledClient:
    """A client the pool handed out: the endpoint it serves, the transport under it and the event loop its connections
    belong to."""

    endpoint: Endpoint
    client: httpx2.AsyncClient
    loop: asyncio.AbstractEventLoop
    transport: httpx.BaseTransport | None = None

    async def post_json(self, url: str, *, body: dict[str, Any], headers: dict[str, str], timeout_s: float) -> object:
        """Send and decode JSON through the SDK pool, keeping httpx2 inside the provider library."""
        try:
            response = await self.client.post(url, json=body, headers=headers, timeout=timeout_s)
        except httpx2.HTTPError as exc:
            raise transport_failure(self.endpoint.provider, exc) from exc
        raise_for_status(response, self.endpoint.provider)
        return response.json()


class HttpClientPool:
    """The HTTP clients of every provider endpoint, shared by all calls to it."""

    def __init__(self) -> None:
        self._clients: dict[str, PooledClient] = {}
        self._retiring: list[tuple[httpx2.AsyncClient, asyncio.TimerHandle]] = []
        self._closing: set[asyncio.Task[None]] = set()

    def client(
        self, endpoint: Endpoint, *, timeout_s: float, transport: httpx.BaseTransport | None = None
    ) -> PooledClient:
        """The endpoint's client, built on first use; one its provider used before with another key, URL or transport
        retires.

        `timeout_s` is the client's default request timeout and how long a retired client stays open for requests it
        may still carry. `transport` replaces the network, as tests and offline harnesses do.
        """
        loop = asyncio.get_running_loop()
        current = self._clients.get(endpoint.provider)
        if (
            current is not None
            and current.endpoint == endpoint
            and current.transport is transport
            and current.loop is loop
            and not current.client.is_closed
        ):
            return current
        if current is not None:
            self._retire(current, after_s=timeout_s)
        client = async_http_client(timeout_s, transport)
        pooled = PooledClient(endpoint=endpoint, client=client, loop=loop, transport=transport)
        self._clients[endpoint.provider] = pooled
        logger.info("http client pooled for provider %s", endpoint.provider)
        return pooled

    def current(self, provider: str) -> PooledClient | None:
        """The client the pool hands out for a provider now, if it built one."""
        return self._clients.get(provider)

    def _retire(self, pooled: PooledClient, *, after_s: float) -> None:
        if pooled.loop is not asyncio.get_running_loop():
            # Its event loop has ended, and the connections with it.
            return
        handle = pooled.loop.call_later(after_s, self._close_retired, pooled.client)
        self._retiring.append((pooled.client, handle))
        logger.info("http client of provider %s retired; it closes in %.0fs", pooled.endpoint.provider, after_s)

    def _close_retired(self, client: httpx2.AsyncClient) -> None:
        self._retiring = [(c, h) for c, h in self._retiring if c is not client]
        task = asyncio.get_running_loop().create_task(_close(client), name="fireside-http-client-close")
        self._closing.add(task)
        task.add_done_callback(self._closing.discard)

    async def aclose(self) -> None:
        """Close every client this event loop can still close, the retired ones included."""
        loop = asyncio.get_running_loop()
        retiring = self._retiring
        self._retiring = []
        for _, handle in retiring:
            handle.cancel()
        clients = [client for client, _ in retiring]
        clients += [pooled.client for pooled in self._clients.values() if pooled.loop is loop]
        self._clients.clear()
        for client in clients:
            await _close(client)
        if self._closing:
            await asyncio.wait(list(self._closing))


async def _close(client: httpx2.AsyncClient) -> None:
    with contextlib.suppress(Exception):
        await client.aclose()


__all__ = ["Endpoint", "HttpClientPool", "PooledClient"]
