"""Anthropic Messages API 适配器（httpx；结构化输出用 tool-use 强制 schema）。"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Sequence
from datetime import UTC, datetime

import httpx

from fireside_llm._providers.base import CompletionRequest, CompletionResult, EmbeddingResult, KeyFn, split_system
from fireside_llm.config import ProviderEndpoint
from fireside_llm.errors import ProviderFailure, ProviderRejected, ProviderUnavailable
from fireside_llm.http import guarded, make_client, raise_for_status
from fireside_llm.models.spec import Availability, ModelSpec

logger = logging.getLogger(__name__)


class AnthropicAdapter:
    name = "anthropic"

    def __init__(self, endpoint: ProviderEndpoint, key_fn: KeyFn, *, transport: httpx.BaseTransport | None = None):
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

    def complete(self, req: CompletionRequest) -> CompletionResult:
        headers = self._headers()
        system, rest = split_system(req.messages)
        body: dict = {
            "model": req.spec.api_model,
            "max_tokens": req.max_tokens,
            "messages": [{"role": m.role, "content": m.content} for m in rest] or [{"role": "user", "content": "."}],
        }
        if system:
            body["system"] = system
        if req.temperature is not None:
            body["temperature"] = req.temperature
        tool_name = None
        if req.json_schema is not None and req.native_schema:
            tool_name = req.schema_name or "output"
            body["tools"] = [
                {
                    "name": tool_name,
                    "description": "按此结构输出结果。",
                    "input_schema": req.json_schema,
                }
            ]
            body["tool_choice"] = {"type": "tool", "name": tool_name}
        logger.debug("anthropic complete model=%s msgs=%d tool=%s", req.spec.api_model, len(rest), tool_name)
        resp = guarded(
            self.name, lambda: self.client.post("/v1/messages", json=body, headers=headers, timeout=req.timeout_s)
        )
        raise_for_status(resp, self.name)
        data = resp.json()
        text_parts: list[str] = []
        tool_input = None
        for block in data.get("content", []):
            if block.get("type") == "tool_use" and (tool_name is None or block.get("name") == tool_name):
                tool_input = block.get("input")
            elif block.get("type") == "text":
                text_parts.append(block.get("text", ""))
        text = json.dumps(tool_input, ensure_ascii=False) if tool_input is not None else "".join(text_parts)
        usage = data.get("usage") or {}
        return CompletionResult(
            text=text,
            tokens_in=int(usage.get("input_tokens", 0)) + int(usage.get("cache_read_input_tokens", 0) or 0),
            tokens_out=int(usage.get("output_tokens", 0)),
            model=data.get("model"),
            finish_reason=data.get("stop_reason"),
        )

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
