"""Explicit provider and model registry for the model gateway."""

from __future__ import annotations

import ipaddress
import re
from typing import Final, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fireside_models.llm import DECISION_PURPOSES, ModelSpec, Purpose, ReasoningEffort

TEST_MODEL_ID = "test:default"
_PROVIDER_NAME = re.compile(r"^[a-z][a-z0-9_-]*$")
#: Official providers, whose YAML key must equal their kind.
OFFICIAL_KINDS = ("anthropic", "openai", "typesafe")
#: Provider kinds that serve decision models only: typed answers with probabilities, never text or tools.
DECISION_KINDS = ("typesafe",)
#: Built-in play reasoning-effort split on OpenAI reasoning models when no explicit effort or boolean ``thinking``
#: setting overrides it: Director runs fast at ``low``, front-stage Narrator and voice forks keep ``medium`` (voice
#: secrecy requires active reasoning), and peripheral play purposes stay lightweight at ``none`` (clamped to the
#: model's lowest accepted effort when ``none`` is unsupported).
DEFAULT_REASONING_EFFORTS: Final[dict[Purpose, ReasoningEffort]] = {
    Purpose.gm_turn: "medium",
    Purpose.gm_voice: "medium",
    Purpose.gm_prep: "low",
    Purpose.seat_turn: "none",
    Purpose.channel_judge: "none",
    Purpose.compact: "none",
}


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

    Official OpenAI always uses Responses. ``openai_compatible`` always uses Chat Completions. ``typesafe`` is
    TypeSafe's System One API, which serves decision models such as Jev and no text model.
    Credentials come from the provider's environment variable or the existing secrets.yaml file.
    """

    model_config = ConfigDict(extra="forbid")

    kind: Literal["anthropic", "openai", "openai_compatible", "plugin", "typesafe"]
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
            "typesafe": "https://api.typesafe.ai",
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
    context_window: int | None = Field(default=None, gt=0)
    max_output_tokens: int | None = Field(default=None, gt=0)
    price_in: int | None = Field(default=None, ge=0)
    price_out: int | None = Field(default=None, ge=0)
    tools: bool | None = None
    json_schema: bool | None = None
    local: bool | None = None
    thinking: bool | None = None
    reasoning_effort: ReasoningEffort | None = None
    prompt_cache: bool | None = None


class DecisionModelConfig(BaseModel):
    """The decision model that answers a purpose, and the threshold applied to its answer.

    A decision model answers predefined questions with a choice, a probability per option and a confidence; it writes
    no text. When its probability of an intervention is strictly greater than ``intervention_threshold``, the
    intervention happens; at or below it, the queue goes on. When the gateway is assembled without its credential, a
    language model answers in its place, and the same threshold holds that model's self-assessed probability.
    """

    model_config = ConfigDict(extra="forbid")

    provider: str
    model: str = Field(min_length=1)
    #: Strictly greater escalates. 1 is excluded: no probability exceeds it, so no intervention could ever happen.
    intervention_threshold: float = Field(ge=0.0, lt=1.0, allow_inf_nan=False)
    #: USD micros per million input tokens. The decision model's output tokens are not billed.
    price_in: int | None = Field(default=None, ge=0)

    @property
    def model_id(self) -> str:
        """The canonical ID of the configured model: ``<provider>:<model>``."""
        return f"{self.provider}:{self.model}"


class DecisionModelsConfig(BaseModel):
    """Purposes that a decision model answers. Only the World Interpreter Judge (`channel_judge`) has one."""

    model_config = ConfigDict(extra="forbid")

    channel_judge: DecisionModelConfig | None = None


class ModelDefaults(BaseModel):
    """Default and low-cost model selections; cheap inherits default when omitted."""

    model_config = ConfigDict(extra="forbid")

    default: str = ""
    cheap: str = ""


class ModelsDevConfig(BaseModel):
    """External metadata settings; this catalog never adds selectable models."""

    model_config = ConfigDict(extra="forbid")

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
    reasoning_effort: ReasoningEffort | None = None
    reasoning_efforts: dict[Purpose, ReasoningEffort] = Field(default_factory=dict)
    prompt_cache: bool = False
    providers: dict[str, ProviderConfig] = Field(default_factory=dict)
    models: dict[str, ModelConfig] = Field(default_factory=dict)
    slots: ModelDefaults = Field(default_factory=ModelDefaults)
    purposes: dict[Purpose, str] = Field(default_factory=dict)
    decision_models: DecisionModelsConfig = Field(default_factory=DecisionModelsConfig)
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
            if provider.kind in OFFICIAL_KINDS and name != provider.kind:
                raise ValueError(
                    f"llm.providers.{name}.kind: official {provider.kind} must use the key {provider.kind!r}"
                )

    def _validate_models(self) -> None:
        for model_id, entry in self.models.items():
            if entry.provider != "test" and entry.provider not in self.providers:
                raise ValueError(f"llm.models.{model_id}.provider: unknown provider {entry.provider!r}")
            provider = self.providers.get(entry.provider)
            if provider is not None and provider.kind in DECISION_KINDS:
                raise ValueError(
                    f"llm.models.{model_id}.provider: {entry.provider!r} serves decision models only; "
                    "declare it under llm.decision_models"
                )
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
        for purpose in self.purposes:
            if purpose in DECISION_PURPOSES:
                raise ValueError(
                    f"llm.purposes.{purpose.value}: {purpose.value} is not a text purpose; "
                    f"llm.decision_models.{purpose.value} answers it, else the model of llm.slots.cheap"
                )
        for path, model_id in references:
            if model_id == "test":
                continue
            if model_id and model_id not in known:
                raise ValueError(f"{path}: unknown configured model {model_id!r}; declare it under llm.models")

    def _validate_decision_models(self) -> None:
        lane = self.decision_models.channel_judge
        if lane is None:
            return
        path = "llm.decision_models.channel_judge.provider"
        provider = self.providers.get(lane.provider)
        if provider is None:
            raise ValueError(f"{path}: unknown provider {lane.provider!r}; declare llm.providers.{lane.provider}")
        if provider.kind not in DECISION_KINDS:
            raise ValueError(
                f"{path}: {lane.provider!r} is a {provider.kind} provider; a decision model needs kind "
                f"{' or '.join(DECISION_KINDS)}"
            )

    @model_validator(mode="after")
    def validate_registry(self) -> LlmConfig:
        self._validate_providers()
        self._validate_models()
        self._validate_references()
        self._validate_decision_models()
        return self

    def decision_model(self, purpose: Purpose) -> DecisionModelConfig | None:
        """The decision model configured for this purpose, or None: a Judge (`channel_judge`) without one is answered
        by the cheap slot's language model, or hands every judged turn to the Narrator when there is none."""
        return self.decision_models.channel_judge if purpose == Purpose.channel_judge else None

    def reasoning_effort_for(self, purpose: Purpose, spec: ModelSpec) -> ReasoningEffort | None:
        """Resolve the reasoning effort for one call, or None to defer to ``thinking`` / the provider default.

        Precedence (most specific wins; explicit ``reasoning_effort`` wins over boolean ``thinking`` at the same level):
          1. ``llm.reasoning_efforts.<purpose>``
          2. ``llm.models.<id>.reasoning_effort``
          3. ``llm.models.<id>.thinking`` (returns None so boolean ``thinking`` governs)
          4. ``llm.reasoning_effort``
          5. ``llm.thinking`` (returns None so boolean ``thinking`` governs)
          6. ``DEFAULT_REASONING_EFFORTS`` for play purposes (other purposes keep the provider default)
        """
        if (by_purpose := self.reasoning_efforts.get(purpose)) is not None:
            return by_purpose
        if spec.reasoning_effort is not None:
            return spec.reasoning_effort
        if spec.thinking is not None:
            return None
        if self.reasoning_effort is not None:
            return self.reasoning_effort
        if self.thinking is not None:
            return None
        return DEFAULT_REASONING_EFFORTS.get(purpose)

    @property
    def test_mode(self) -> bool:
        return (self.model or "").strip().lower() in ("test", TEST_MODEL_ID)
