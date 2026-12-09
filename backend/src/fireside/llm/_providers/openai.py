"""Probe OpenAI-compatible endpoints."""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from typing import Any

import httpx
from fireside_llmkit.errors import ProviderFailure, ProviderRejected, ProviderUnavailable
from fireside_llmkit.http import guarded, make_client, raise_for_status

from fireside.llm._providers.base import KeyFn
from fireside.llm.config import ProviderEndpoint
from fireside.models.llm import Availability, ModelSpec

logger = logging.getLogger(__name__)


class OpenAIAdapter:
    name = "openai"
    key_required = True

    def __init__(
        self,
        endpoint: ProviderEndpoint,
        key_fn: KeyFn,
        *,
        transport: httpx.BaseTransport | None = None,
        name: str | None = None,
    ) -> None:
        if name:
            self.name = name
        self.endpoint = endpoint
        self.key_fn = key_fn
        self.client = make_client(
            endpoint.base_url or "https://api.openai.com/v1",
            timeout_s=endpoint.timeout_s or 300.0,
            transport=transport,
        )

    def _headers(self) -> dict[str, str]:
        key = self.key_fn()
        if not key:
            if self.key_required:
                raise ProviderUnavailable(self.name, "missing api key", reason="missing_key")
            return {"content-type": "application/json"}
        return {"authorization": f"Bearer {key}", "content-type": "application/json"}

    def _url(self, path: str) -> str:
        return path.lstrip("/")  # The base URL already includes /v1.

    def _get_models(self) -> list[dict[str, Any]]:
        headers = self._headers()
        resp = guarded(self.name, lambda: self.client.get(self._url("/models"), headers=headers))
        raise_for_status(resp, self.name)
        data = resp.json()
        return list(data.get("data", [])) if isinstance(data, dict) else []

    def ping(self) -> Availability:
        now = datetime.now(UTC)
        t0 = time.monotonic()
        try:
            self._get_models()
        except ProviderUnavailable as exc:
            return Availability(ok=False, detail=exc.reason, checked_at=now)
        except ProviderRejected as exc:
            return Availability(ok=False, detail="rejected", checked_at=now, extra={"status": exc.status})
        except ProviderFailure:
            return Availability(ok=False, detail="unreachable", checked_at=now)
        return Availability(ok=True, latency_ms=int((time.monotonic() - t0) * 1000), detail="ok", checked_at=now)

    def list_models(self) -> list[ModelSpec]:
        return []

    def close(self) -> None:
        self.client.close()
