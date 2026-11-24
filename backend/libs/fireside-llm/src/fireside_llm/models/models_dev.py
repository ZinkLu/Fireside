"""Parse and store the models.dev catalog."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache
from importlib import resources
from pathlib import Path
from urllib.parse import urlparse

import httpx
from fireside_kernel.clock import iso, parse_iso
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from fireside_llm.config import is_local_url
from fireside_llm.http import guarded, raise_for_status
from fireside_llm.models.spec import ModelInfo, ModelSpec
from fireside_llm.purposes import Tier

logger = logging.getLogger(__name__)

MODELS_DEV_URL = "https://models.dev/api.json"
SNAPSHOT_FILE = "models_dev.json"
SOURCE_NAME = "models.dev"

#: Map built-in providers to their models.dev identifiers.
BUILTIN_SOURCES: Mapping[str, str] = {"anthropic": "anthropic", "openai": "openai"}

#: The bundled snapshot covers built-in providers and common compatible endpoints and external harnesses.
#: Refresh the catalog to include additional providers.
SNAPSHOT_PROVIDERS: tuple[str, ...] = (
    "anthropic",
    "openai",
    "alibaba-cn",
    "deepseek",
    "google",  # Gemini pricing and capabilities also match compatible endpoints on the same host.
    "groq",
    "minimax-cn",
    "mistral",
    "moonshotai",
    "moonshotai-cn",
    "siliconflow-cn",
    "xai",
    "zhipuai",
)


class _Wire(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class DevCost(_Wire):
    input: float | None = None
    output: float | None = None
    cache_read: float | None = None
    cache_write: float | None = None


class DevLimit(_Wire):
    context: int | None = None
    input: int | None = None
    output: int | None = None


class DevModalities(_Wire):
    input: tuple[str, ...] = ()
    output: tuple[str, ...] = ()


class DevModel(_Wire):
    id: str
    name: str | None = None
    family: str | None = None
    type: str | None = None  # Empty denotes chat. Other categories include embedding and reranking.
    attachment: bool | None = None
    reasoning: bool | None = None
    tool_call: bool | None = None
    structured_output: bool | None = None
    open_weights: bool | None = None
    knowledge: str | None = None
    release_date: str | None = None
    last_updated: str | None = None
    status: str | None = None  # alpha | beta | deprecated
    modalities: DevModalities | None = None
    limit: DevLimit | None = None
    cost: DevCost | None = None


class DevProvider(_Wire):
    id: str
    name: str | None = None
    api: str | None = None  # Compatible endpoint URL, absent for built-in providers.
    doc: str | None = None
    models: dict[str, DevModel] = Field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class ModelsDevData:
    providers: Mapping[str, DevProvider] = field(default_factory=dict)
    fetched_at: datetime | None = None
    origin: str = "snapshot"  # snapshot | cache

    @property
    def model_count(self) -> int:
        return sum(len(p.models) for p in self.providers.values())


def parse_providers(raw: object) -> dict[str, DevProvider]:
    """Extract provider records from the catalog."""
    if not isinstance(raw, Mapping):
        raise ValueError("Expected a models.dev data object")
    out: dict[str, DevProvider] = {}
    skipped = 0
    for pid, praw in raw.items():
        if not isinstance(praw, Mapping):
            skipped += 1
            continue
        models: dict[str, DevModel] = {}
        mraw = praw.get("models")
        for mid, m in mraw.items() if isinstance(mraw, Mapping) else ():
            try:
                models[str(mid)] = DevModel.model_validate(m)
            except ValidationError:
                skipped += 1
        try:
            out[str(pid)] = DevProvider(
                id=str(pid), name=praw.get("name"), api=praw.get("api"), doc=praw.get("doc"), models=models
            )
        except ValidationError:
            skipped += 1
    if skipped:
        logger.info("models.dev data: skipped %d malformed provider/model entr(ies)", skipped)
    return out


def parse_document(raw: object, *, origin: str) -> ModelsDevData:
    """Validate the external document."""
    if not isinstance(raw, Mapping):
        raise ValueError("Expected a models.dev snapshot object")
    fetched = raw.get("fetched_at")
    return ModelsDevData(
        providers=parse_providers(raw.get("providers", {})),
        fetched_at=parse_iso(fetched) if isinstance(fetched, str) else None,
        origin=origin,
    )


def dump_document(data: ModelsDevData, *, url: str = MODELS_DEV_URL) -> str:
    """Serialize a validated catalog snapshot."""

    def compact(value: object) -> str:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=False)

    lines = [f'{{"source":{compact(url)},"fetched_at":{compact(iso(data.fetched_at))},"providers":{{']
    providers = sorted(data.providers.values(), key=lambda p: p.id)
    for i, p in enumerate(providers):
        head = compact(p.model_dump(mode="json", exclude_none=True, exclude={"models"}))[:-1]
        lines.append(f'{compact(p.id)}:{head},"models":{{')
        models = sorted(p.models.values(), key=lambda m: m.id)
        for j, m in enumerate(models):
            body = compact(m.model_dump(mode="json", exclude_none=True, exclude_defaults=True))
            lines.append(f"{compact(m.id)}:{body}{',' if j < len(models) - 1 else ''}")
        lines.append("}}" + ("," if i < len(providers) - 1 else ""))
    lines.append("}}")
    return "\n".join(lines) + "\n"


@lru_cache(maxsize=1)
def bundled_snapshot() -> ModelsDevData:
    text = (resources.files("fireside_llm.models") / SNAPSHOT_FILE).read_text(encoding="utf-8")
    data = parse_document(json.loads(text), origin="snapshot")
    logger.info("models.dev snapshot %s: %d model(s)", iso(data.fetched_at), data.model_count)
    return data


def text_model(m: DevModel) -> bool:
    """Recognize a text-capable model."""
    if m.type == "reranking":
        return False
    output = set(m.modalities.output) if m.modalities else set()
    return output <= {"text"}


def embedding_model(m: DevModel) -> bool:
    return m.type == "embedding" or "embedding" in (m.family or "") or "embedding" in m.id


def _micros(usd_per_million: float | None) -> int | None:
    return None if usd_per_million is None or usd_per_million < 0 else round(usd_per_million * 1_000_000)


def _context_window(m: DevModel) -> int:
    lim = m.limit or DevLimit()
    window = lim.context or 0
    if lim.input and lim.output:  # An explicit input limit caps the total window at input plus output.
        window = min(window, lim.input + lim.output) if window else lim.input + lim.output
    return window or 128_000


def model_info(m: DevModel, *, source: str) -> ModelInfo:
    cost = m.cost or DevCost()
    modalities = m.modalities or DevModalities()
    return ModelInfo(
        name=m.name or m.id,
        family=m.family or "",
        release_date=m.release_date or "",
        knowledge=m.knowledge or "",
        reasoning=bool(m.reasoning),
        tool_call=bool(m.tool_call),
        structured_output=bool(m.structured_output),
        open_weights=bool(m.open_weights),
        input_modalities=modalities.input,
        output_modalities=modalities.output,
        price_cache_read=_micros(cost.cache_read),
        price_cache_write=_micros(cost.cache_write),
        status=m.status or "",
        source=source,
    )


def to_spec(m: DevModel, *, model_id: str, provider: str, source: str) -> ModelSpec:
    """Build a model specification from external metadata."""
    embed = embedding_model(m)
    caps: set[str] = {"embeddings"} if embed else {"streaming"}
    if not embed:
        if m.tool_call:
            caps.add("tools")
        if m.structured_output:
            caps.add("json_schema")
        if m.modalities and "image" in m.modalities.input:
            caps.add("vision")
        if m.reasoning:
            caps.add("reasoning")
    cost = m.cost
    price_in = _micros(cost.input) if cost else None
    price_out = _micros(cost.output) if cost else None
    if embed and price_in is not None:
        price_out = price_out or 0
    return ModelSpec(
        id=model_id,
        provider=provider,
        tier=Tier.standard,
        context_window=_context_window(m),
        price_in=price_in,
        price_out=price_out,
        capabilities=frozenset(caps),
        max_output_tokens=0 if embed else (m.limit.output if m.limit and m.limit.output else 4096),
        auto=False,
        info=model_info(m, source=source),
    )


def builtin_specs(data: ModelsDevData) -> list[ModelSpec]:
    """Load bundled model specifications."""
    out: list[ModelSpec] = []
    for provider, source in BUILTIN_SOURCES.items():
        dev = data.providers.get(source)
        for m in dev.models.values() if dev else ():
            if text_model(m):
                out.append(to_spec(m, model_id=f"{provider}:{m.id}", provider=provider, source=source))
    return out


def local_url(url: str) -> bool:
    """Identify an endpoint running locally."""
    return is_local_url(url)


def match_sources(data: ModelsDevData, *, endpoint_name: str, base_url: str) -> list[DevProvider]:
    """Match candidate provider IDs to the configured endpoint."""
    if local_url(base_url):
        return []
    host = (urlparse(base_url).hostname or "").lower()
    same_host = [p for p in data.providers.values() if p.api and (urlparse(p.api).hostname or "").lower() == host]
    if same_host:
        return sorted(same_host, key=lambda p: (p.id != endpoint_name, p.id))
    named = data.providers.get(endpoint_name)
    return [named] if named else []


class ModelsDevStore:
    """Persist and refresh the external catalog."""

    def __init__(
        self,
        *,
        cache_path: Path | None,
        url: str = MODELS_DEV_URL,
        timeout_s: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.cache_path = cache_path
        self.url = url
        self.timeout_s = timeout_s
        self.transport = transport

    def load(self) -> ModelsDevData:
        """Load the active cache or bundled snapshot."""
        snapshot = bundled_snapshot()
        cached = self._read_cache()
        if cached is None or cached.fetched_at is None:
            return snapshot
        if snapshot.fetched_at is not None and cached.fetched_at <= snapshot.fetched_at:
            logger.info("models.dev cache %s is older than the bundled snapshot; ignored", iso(cached.fetched_at))
            return snapshot
        return cached

    def _read_cache(self) -> ModelsDevData | None:
        if self.cache_path is None or not self.cache_path.is_file():
            return None
        try:
            data = parse_document(json.loads(self.cache_path.read_text(encoding="utf-8")), origin="cache")
        except (OSError, ValueError):
            logger.warning("models.dev cache %s is unreadable; using the bundled snapshot", self.cache_path)
            return None
        logger.info("models.dev cache %s: %d model(s)", iso(data.fetched_at), data.model_count)
        return data

    def fetch(self, now: datetime) -> ModelsDevData:
        """Fetch the external catalog with a bounded response size."""
        with httpx.Client(timeout=self.timeout_s, transport=self.transport, follow_redirects=True) as client:
            resp = guarded(SOURCE_NAME, lambda: client.get(self.url, headers={"accept": "application/json"}))
            raise_for_status(resp, SOURCE_NAME)
            raw = resp.json()
        providers = parse_providers(raw)
        if not any(providers.get(s) and providers[s].models for s in BUILTIN_SOURCES.values()):
            raise ValueError("The catalog contains no Anthropic or OpenAI models")
        data = ModelsDevData(providers=providers, fetched_at=now, origin="cache")
        self._write_cache(data)
        logger.info("models.dev fetched: %d provider(s), %d model(s)", len(providers), data.model_count)
        return data

    def _write_cache(self, data: ModelsDevData) -> None:
        if self.cache_path is None:
            return
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache_path.with_suffix(".tmp")
            tmp.write_text(dump_document(data, url=self.url), encoding="utf-8")
            os.replace(tmp, self.cache_path)
        except OSError:
            logger.exception("could not write models.dev cache %s", self.cache_path)


def write_snapshot(path: Path | None = None, *, now: datetime, url: str = MODELS_DEV_URL) -> ModelsDevData:
    """Atomically replace the cached catalog."""
    full = ModelsDevStore(cache_path=None, url=url).fetch(now)
    kept = {
        pid: p.model_copy(update={"models": {k: m for k, m in p.models.items() if text_model(m)}})
        for pid, p in full.providers.items()
        if pid in SNAPSHOT_PROVIDERS
    }
    data = ModelsDevData(providers=kept, fetched_at=now, origin="snapshot")
    target = path or Path(str(resources.files("fireside_llm.models") / SNAPSHOT_FILE))
    target.write_text(dump_document(data, url=url), encoding="utf-8")
    logger.info("models.dev snapshot written to %s: %d model(s)", target, data.model_count)
    return data
