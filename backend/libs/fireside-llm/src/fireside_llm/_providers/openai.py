"""OpenAI Chat Completions 适配器（``response_format: json_schema``）。OpenAI 兼容端点继承它。"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import httpx

from fireside_llm._providers.base import CompletionRequest, CompletionResult, EmbeddingResult, KeyFn
from fireside_llm.config import ProviderEndpoint
from fireside_llm.errors import ProviderFailure, ProviderRejected, ProviderUnavailable
from fireside_llm.http import guarded, make_client, raise_for_status
from fireside_llm.models.spec import Availability, ModelSpec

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
            endpoint.base_url or "https://api.openai.com/v1", timeout_s=endpoint.timeout_s, transport=transport
        )

    def _headers(self) -> dict[str, str]:
        key = self.key_fn()
        if not key:
            if self.key_required:
                raise ProviderUnavailable(self.name, "missing api key", reason="missing_key")
            return {"content-type": "application/json"}
        return {"authorization": f"Bearer {key}", "content-type": "application/json"}

    def _url(self, path: str) -> str:
        return path.lstrip("/")  # 相对 base_url（base_url 已含 /v1）

    def complete(self, req: CompletionRequest) -> CompletionResult:
        headers = self._headers()
        body: dict[str, Any] = {
            "model": req.spec.api_model,
            "messages": [{"role": m.role, "content": m.content} for m in req.messages],
            "max_tokens": req.max_tokens,
        }
        if req.temperature is not None:
            body["temperature"] = req.temperature
        if req.json_schema is not None and req.native_schema:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": req.schema_name or "output", "schema": req.json_schema, "strict": False},
            }
        logger.debug(
            "%s complete model=%s msgs=%d schema=%s", self.name, req.spec.api_model, len(req.messages), req.schema_name
        )
        resp = guarded(
            self.name,
            lambda: self.client.post(self._url("/chat/completions"), json=body, headers=headers, timeout=req.timeout_s),
        )
        raise_for_status(resp, self.name)
        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            raise ProviderRejected(self.name, "no choices in response", status=resp.status_code)
        msg = choices[0].get("message") or {}
        if msg.get("refusal"):
            raise ProviderRejected(self.name, str(msg.get("refusal")), status=resp.status_code, reason="content_policy")
        usage = data.get("usage") or {}
        return CompletionResult(
            text=msg.get("content") or "",
            tokens_in=int(usage.get("prompt_tokens", 0)),
            tokens_out=int(usage.get("completion_tokens", 0)),
            model=data.get("model"),
            finish_reason=choices[0].get("finish_reason"),
        )

    def embed(self, spec: ModelSpec, texts: Sequence[str], *, timeout_s: float) -> EmbeddingResult:
        headers = self._headers()
        body = {"model": spec.api_model, "input": list(texts)}
        resp = guarded(
            self.name, lambda: self.client.post(self._url("/embeddings"), json=body, headers=headers, timeout=timeout_s)
        )
        raise_for_status(resp, self.name)
        data = resp.json()
        items = sorted(data.get("data", []), key=lambda d: d.get("index", 0))
        usage = data.get("usage") or {}
        return EmbeddingResult(
            vectors=[list(map(float, d["embedding"])) for d in items], tokens_in=int(usage.get("prompt_tokens", 0))
        )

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
