"""Probe the Anthropic endpoint and credentials."""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime

import httpx
from fireside_llmkit.errors import ProviderFailure, ProviderRejected, ProviderUnavailable
from fireside_llmkit.http import guarded, make_client, raise_for_status

from fireside.llm._providers.base import KeyFn
from fireside.llm.config import ProviderEndpoint
from fireside.models.llm import Availability, ModelSpec

logger = logging.getLogger(__name__)


class AnthropicAdapter:
    name = "anthropic"

    def __init__(
        self, endpoint: ProviderEndpoint, key_fn: KeyFn, *, transport: httpx.BaseTransport | None = None
    ) -> None:
        self.endpoint = endpoint
        self.key_fn = key_fn
        self.client = make_client(
            endpoint.base_url or "https://api.anthropic.com",
            timeout_s=endpoint.timeout_s or 300.0,
            transport=transport,
        )

    def _headers(self) -> dict[str, str]:
        key = self.key_fn()
        if not key:
            raise ProviderUnavailable(self.name, "missing api key", reason="missing_key")
        return {
            "x-api-key": key,
            "anthropic-version": self.endpoint.api_version or "2023-06-01",
            "content-type": "application/json",
        }

    def ping(self) -> Availability:
        now = datetime.now(UTC)
        try:
            headers = self._headers()
        except ProviderUnavailable:
            return Availability(ok=False, detail="missing_key", checked_at=now)
        t0 = time.monotonic()
        try:
            resp = guarded(self.name, lambda: self.client.get("/v1/models", headers=headers, params={"limit": 1}))
            raise_for_status(resp, self.name)
        except ProviderRejected as exc:
            return Availability(ok=False, detail="rejected", checked_at=now, extra={"status": exc.status})
        except ProviderFailure:
            return Availability(ok=False, detail="unreachable", checked_at=now)
        return Availability(ok=True, latency_ms=int((time.monotonic() - t0) * 1000), detail="ok", checked_at=now)

    def list_models(self) -> list[ModelSpec]:
        return []

    def close(self) -> None:
        self.client.close()
