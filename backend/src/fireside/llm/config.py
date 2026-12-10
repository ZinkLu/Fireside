"""Explicit provider and model registry for the model gateway."""

from __future__ import annotations

import ipaddress
import re
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fireside.models.llm import Purpose, Tier

TEST_MODEL_ID = "test:default"
_PROVIDER_NAME = re.compile(r"^[a-z][a-z0-9_-]*$")


def is_local_url(url: str) -> bool:
    """Determine whether this endpoint is local."""
    host = (urlparse(url).hostname or "").lower()
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return not host or "." not in host or host.endswith((".localhost", ".local", ".lan", ".internal"))
    return addr.is_loopback or addr.is_private or addr.is_link_local


class ProviderEndpoint(BaseModel):
    """Internal adapter endpoint settings."""

    base_url: str = ""
    timeout_s: float | None = None
    max_concurrency: int | None = None
    api_version: str | None = None


class ProviderConfig(BaseModel):
    """One explicitly named provider.

    Official OpenAI always uses Responses. ``openai_compatible`` always uses Chat Completions.
    Credentials come from the provider's environment variable or the existing secrets.yaml file.
    """

    model_config = ConfigDict(extra="forbid")

    kind: Literal["anthropic", "openai", "openai_compatible", "plugin"]
    base_url: str | None = None
    timeout_s: float | None = Field(default=None, gt=0)
    max_concurrency: int | None = Field(default=None, ge=1)
    api_version: str | None = None
    local: bool | None = None

    @model_validator(mode="after")
    def complete_endpoint(self) -> ProviderConfig:
        if self.kind == "openai_compatible" and not self.base_url:
            raise ValueError("base_url is required for an openai_compatible provider")
        return self

    def adapter_name(self, key: str) -> str:
        return f"openai_compatible:{key}" if self.kind == "openai_compatible" else key

    def endpoint(self, key: str, timeout_s: float) -> ProviderEndpoint:
        defaults = {
            "anthropic": "https://api.anthropic.com",
            "openai": "https://api.openai.com/v1",
        }
        return ProviderEndpoint(
            base_url=self.base_url or defaults.get(key, ""),
            timeout_s=self.timeout_s if self.timeout_s is not None else timeout_s,
            max_concurrency=self.max_concurrency,
            api_version=self.api_version,
        )

    def is_local(self, key: str) -> bool:
        if self.kind != "openai_compatible":
            return False
        url = self.base_url or ""
        return self.local if self.local is not None else is_local_url(url)


class ModelConfig(BaseModel):
    """One selectable provider-side model, keyed by its canonical runtime model ID."""

    model_config = ConfigDict(extra="forbid")

    provider: str
    model: str = Field(min_length=1)
    tier: Tier | None = None
    context_window: int | None = Field(default=None, gt=0)
    max_output_tokens: int | None = Field(default=None, gt=0)
    price_in: int | None = Field(default=None, ge=0)
    price_out: int | None = Field(default=None, ge=0)
    tools: bool | None = None
    json_schema: bool | None = None
    local: bool | None = None
    thinking: bool | None = None
    prompt_cache: bool | None = None


class ModelDefaults(BaseModel):
    """Default and low-cost model selections; cheap inherits default when omitted."""

    model_config = ConfigDict(extra="forbid")

    default: str = ""
    cheap: str = ""


class ModelsDevConfig(BaseModel):
    """External metadata settings; this catalog never adds selectable models."""

    model_config = ConfigDict(extra="forbid")

    url: str = "https://models.dev/api.json"
    timeout_s: float = 30.0
    cache_path: str | None = None


class TestModelConfig(BaseModel):
    __test__ = False
    replay_path: str | None = None


class LimitsConfig(BaseModel):
    per_provider_concurrency: int = 4
    default_max_output_tokens: int | None = None
    availability_ttl_s: float = 60.0


class RetryConfig(BaseModel):
    max_retries: int = 3
    base_delay_s: float = 1.0
    jitter: float = 0.2
    max_retry_after_s: float = 60.0


class LlmConfig(BaseModel):
    """The sole operational model configuration."""

    model_config = ConfigDict(extra="forbid")

    load_entry_points: bool = True
    model: str | None = None
    timeout_s: float = Field(default=300.0, gt=0)
    thinking: bool | None = None
    prompt_cache: bool = False
    providers: dict[str, ProviderConfig] = Field(default_factory=dict)
    models: dict[str, ModelConfig] = Field(default_factory=dict)
    slots: ModelDefaults = Field(default_factory=ModelDefaults)
    purposes: dict[Purpose, str] = Field(default_factory=dict)
    limits: LimitsConfig = Field(default_factory=LimitsConfig)
    retry: RetryConfig = Field(default_factory=RetryConfig)
    models_dev: ModelsDevConfig = Field(default_factory=ModelsDevConfig)
    test: TestModelConfig = Field(default_factory=TestModelConfig)
    keep_prompts: bool = False
    prompts_dir: str | None = None

    def _validate_providers(self) -> None:
        for name, provider in self.providers.items():
            if not _PROVIDER_NAME.fullmatch(name):
                raise ValueError(
                    f"llm.providers.{name}: use a lowercase provider name matching {_PROVIDER_NAME.pattern}"
                )
            if provider.kind in ("anthropic", "openai") and name != provider.kind:
                raise ValueError(
                    f"llm.providers.{name}.kind: official {provider.kind} must use the key {provider.kind!r}"
                )

    def _validate_models(self) -> None:
        for model_id, entry in self.models.items():
            if entry.provider != "test" and entry.provider not in self.providers:
                raise ValueError(f"llm.models.{model_id}.provider: unknown provider {entry.provider!r}")
            expected_id = f"{entry.provider}:{entry.model}"
            if model_id != expected_id:
                raise ValueError(f"llm.models.{model_id}: key must be the canonical ID {expected_id!r}")

    def _validate_references(self) -> None:
        known = {TEST_MODEL_ID, *self.models}
        references = [
            ("llm.model", self.model),
            ("llm.slots.default", self.slots.default),
            ("llm.slots.cheap", self.slots.cheap),
            *((f"llm.purposes.{purpose.value}", model) for purpose, model in self.purposes.items()),
        ]
        for path, model_id in references:
            if model_id == "test":
                continue
            if model_id and model_id not in known:
                raise ValueError(f"{path}: unknown configured model {model_id!r}; declare it under llm.models")

    @model_validator(mode="after")
    def validate_registry(self) -> LlmConfig:
        self._validate_providers()
        self._validate_models()
        self._validate_references()
        return self

    @property
    def test_mode(self) -> bool:
        return (self.model or "").strip().lower() in ("test", TEST_MODEL_ID)
