"""OpenAI 兼容端点（Ollama ``/v1``、LM Studio、vLLM、llama.cpp server）。

- key 可选；
- ``list_models`` 通过 ``GET /models`` 发现模型，登记为 ``tier=local``、价格 0；
- 无 json_schema 能力时由网关走"提示词 + 后校验 + 修复"路径。
"""

from __future__ import annotations

import logging
from typing import override

import httpx

from fireside_llm._providers.base import KeyFn
from fireside_llm._providers.openai import OpenAIAdapter
from fireside_llm.config import CompatibleEndpoint, ProviderEndpoint
from fireside_llm.errors import ProviderFailure
from fireside_llm.models.spec import ModelSpec
from fireside_llm.purposes import Tier

logger = logging.getLogger(__name__)


def compatible_provider_name(endpoint_name: str) -> str:
    return f"openai_compatible:{endpoint_name}"


def compatible_model_id(endpoint_name: str, model: str) -> str:
    return f"{endpoint_name}:{model}"


class OpenAICompatibleAdapter(OpenAIAdapter):
    key_required = False

    def __init__(
        self, endpoint: CompatibleEndpoint, key_fn: KeyFn, *, transport: httpx.BaseTransport | None = None
    ) -> None:
        super().__init__(
            ProviderEndpoint(base_url=endpoint.base_url, timeout_s=endpoint.timeout_s),
            key_fn,
            transport=transport,
            name=compatible_provider_name(endpoint.name),
        )
        self.compat = endpoint

    def spec_for(self, model: str) -> ModelSpec:
        caps = {"local"}
        if self.compat.json_schema:
            caps.add("json_schema")
        if self.compat.embeddings:
            caps.add("embeddings")
        return ModelSpec(
            id=compatible_model_id(self.compat.name, model),
            provider=self.name,
            tier=Tier.local,
            context_window=self.compat.context_window,
            price_in=0,
            price_out=0,
            capabilities=frozenset(caps),
            max_output_tokens=self.compat.max_output_tokens,
            model_name=model,
            local=True,
        )

    @override
    def list_models(self) -> list[ModelSpec]:
        names: list[str] = list(self.compat.models)
        if self.compat.discover:
            try:
                for item in self._get_models():
                    mid = item.get("id") if isinstance(item, dict) else None
                    if mid and mid not in names:
                        names.append(str(mid))
            except ProviderFailure as exc:
                logger.warning("model discovery on %s failed: %s", self.name, exc)
                raise
        logger.info("endpoint %s offers %d model(s)", self.name, len(names))
        return [self.spec_for(n) for n in names]
