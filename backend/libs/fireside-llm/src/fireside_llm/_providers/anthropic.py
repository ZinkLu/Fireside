"""Anthropic Messages API 适配器（httpx；补全走 pydantic-ai，这里只做 ping / list_models / embed）。"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from datetime import UTC, datetime

import httpx

from fireside_llm._providers.base import EmbeddingResult, KeyFn
from fireside_llm.config import ProviderEndpoint
from fireside_llm.errors import ProviderFailure, ProviderRejected, ProviderUnavailable
from fireside_llm.http import guarded, make_client, raise_for_status
from fireside_llm.models.spec import Availability, ModelSpec

logger = logging.getLogger(__name__)


class AnthropicAdapter:
    name = "anthropic"

    def __init__(
        self, endpoint: ProviderEndpoint, key_fn: KeyFn, *, transport: httpx.BaseTransport | None = None
    ) -> None:
        self.endpoint = endpoint
        self.key_fn = key_fn
        self.client = make_client(
            endpoint.base_url or "https://api.anthropic.com", timeout_s=endpoint.timeout_s, transport=transport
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

    def embed(self, spec: ModelSpec, texts: Sequence[str], *, timeout_s: float) -> EmbeddingResult:
        raise ProviderRejected(self.name, "embeddings not supported by anthropic", status=400)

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
