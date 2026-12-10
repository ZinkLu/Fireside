"""OpenAI-compatible Chat Completions adapter for a declared endpoint."""

from __future__ import annotations

import httpx

from fireside.llm._providers.base import KeyFn
from fireside.llm._providers.openai import OpenAIAdapter
from fireside.llm.config import ProviderConfig


def compatible_provider_name(endpoint_name: str) -> str:
    return f"openai_compatible:{endpoint_name}"


class OpenAICompatibleAdapter(OpenAIAdapter):
    """Chat Completions, regardless of the provider-side model name."""

    key_required = False

    def __init__(
        self,
        name: str,
        endpoint: ProviderConfig,
        key_fn: KeyFn,
        *,
        transport: httpx.BaseTransport | None = None,
        default_timeout_s: float = 300.0,
    ) -> None:
        super().__init__(
            endpoint.endpoint(name, endpoint.timeout_s or default_timeout_s),
            key_fn,
            transport=transport,
            name=compatible_provider_name(name),
        )
        self.compat = endpoint
