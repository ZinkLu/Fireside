"""Model gateway, rate and endpoint configuration."""

from __future__ import annotations

import ipaddress
from urllib.parse import urlparse

from pydantic import BaseModel, Field

TEST_MODEL_ID = "test:default"


def is_local_url(url: str) -> bool:
    """Determine whether this endpoint is local."""
    host = (urlparse(url).hostname or "").lower()
    try:
        # Parse IP literals first so public IPv6 addresses cannot pass as local single-label hosts.
        addr = ipaddress.ip_address(host)
    except ValueError:
        # Single-label LAN hosts and private domains are treated as local.
        return not host or "." not in host or host.endswith((".localhost", ".local", ".lan", ".internal"))
    return addr.is_loopback or addr.is_private or addr.is_link_local


class ProviderEndpoint(BaseModel):
    base_url: str = ""
    timeout_s: float | None = None  # None → LlmConfig.timeout_s
    max_concurrency: int | None = None  # None → limits.per_provider_concurrency
    api_version: str | None = None  # Provider-specific headers such as anthropic-version.


class CompatibleEndpoint(BaseModel):
    """Configuration for a named OpenAI-compatible endpoint."""

    name: str = "local"
    base_url: str = "http://127.0.0.1:11434/v1"
    timeout_s: float | None = None  # None → LlmConfig.timeout_s
    max_concurrency: int | None = None
    discover: bool = True  # Discover hosted models at startup and refresh.
    models: list[str] = Field(default_factory=list)  # Additional models registered without discovery.
    context_window: int = 32_768
    max_output_tokens: int = 4096
    json_schema: bool = False  # Support for response_format=json_schema.
    # Native tool calling, which AI hosting and authoring require. Unset: the matched models.dev entry decides.
    tools: bool | None = None
    local: bool | None = None  # Infer from the URL when unset. Remote paid endpoints can set this explicitly.

    def is_local(self) -> bool:
        """Return the pricing locality of this endpoint."""
        return self.local if self.local is not None else is_local_url(self.base_url)


class ProvidersConfig(BaseModel):
    plugins: dict[str, ProviderEndpoint] = Field(default_factory=dict)
    anthropic: ProviderEndpoint = Field(
        default_factory=lambda: ProviderEndpoint(base_url="https://api.anthropic.com", api_version="2023-06-01")
    )
    openai: ProviderEndpoint = Field(default_factory=lambda: ProviderEndpoint(base_url="https://api.openai.com/v1"))
    compatible: list[CompatibleEndpoint] = Field(default_factory=list)


class LimitsConfig(BaseModel):
    per_provider_concurrency: int = 4
    # Omit max_tokens by default and defer to each provider's native default unless explicitly configured.
    default_max_output_tokens: int | None = None
    availability_ttl_s: float = 60.0


class RetryConfig(BaseModel):
    max_retries: int = 3
    base_delay_s: float = 1.0
    jitter: float = 0.2
    # Bound provider Retry-After delays so time remains for retries.
    max_retry_after_s: float = 60.0


class ModelOverride(BaseModel):
    """Locally supplied model catalog metadata."""

    provider: str | None = None
    model_name: str | None = None
    tier: str | None = None
    context_window: int | None = None
    price_in: int | None = None
    price_out: int | None = None
    capabilities: list[str] | None = None
    max_output_tokens: int | None = None
    local: bool | None = None


class ModelsDevConfig(BaseModel):
    """External model catalog settings."""

    url: str = "https://models.dev/api.json"
    timeout_s: float = 30.0
    cache_path: str | None = None  # Defaults to $FIRESIDE_HOME/cache/models-dev.json.


class TestModelConfig(BaseModel):
    __test__ = False  # Exclude this utility from pytest collection.
    replay_path: str | None = None


class LlmConfig(BaseModel):
    load_entry_points: bool = True
    model: str | None = None  # Force a model for every call. The test alias selects test:default.
    # Single unified timeout governing an entire logical run (model requests, retries, and tool calls).
    timeout_s: float = Field(default=300.0, gt=0)
    # Optional provider parameters; omitted by default so providers use their native defaults.
    thinking: bool | None = None
    prompt_cache: bool = False
    providers: ProvidersConfig = Field(default_factory=ProvidersConfig)
    limits: LimitsConfig = Field(default_factory=LimitsConfig)
    retry: RetryConfig = Field(default_factory=RetryConfig)
    models: dict[str, ModelOverride] = Field(default_factory=dict)
    models_dev: ModelsDevConfig = Field(default_factory=ModelsDevConfig)
    test: TestModelConfig = Field(default_factory=TestModelConfig)
    keep_prompts: bool = False
    prompts_dir: str | None = None  # Defaults to $FIRESIDE_HOME/logs/prompts.

    @property
    def test_mode(self) -> bool:
        return (self.model or "").strip().lower() in ("test", TEST_MODEL_ID)


class ModelDefaults(BaseModel):
    """Default and low-cost model selections."""

    default: str = Field("", description="Default model when a role has no override")
    cheap: str = Field("", description="Model for classification and summarization")
