"""Fireside's models.dev data: the bundled snapshot, model specifications and endpoint matching."""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from datetime import datetime
from functools import lru_cache
from importlib import resources
from pathlib import Path
from urllib.parse import urlparse

import httpx
from fireside_kernel.clock import iso
from fireside_llmkit.models_dev import (
    MODELS_DEV_URL,
    DevCost,
    DevLimit,
    DevModalities,
    DevModel,
    DevProvider,
    ModelsDevData,
    embedding_model,
    fetch_catalog,
    parse_document,
    read_document,
    text_model,
    write_document,
)

from fireside.llm.config import is_local_url
from fireside.models.llm import ModelInfo, ModelSpec, Tier

logger = logging.getLogger(__name__)

SNAPSHOT_FILE = "models_dev.json"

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


@lru_cache(maxsize=1)
def bundled_snapshot() -> ModelsDevData:
    text = (resources.files("fireside.llm.models") / SNAPSHOT_FILE).read_text(encoding="utf-8")
    data = parse_document(json.loads(text), origin="snapshot")
    logger.info("models.dev snapshot %s: %d model(s)", iso(data.fetched_at), data.model_count)
    return data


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
            data = read_document(self.cache_path, origin="cache")
        except (OSError, ValueError):
            logger.warning("models.dev cache %s is unreadable; using the bundled snapshot", self.cache_path)
            return None
        logger.info("models.dev cache %s: %d model(s)", iso(data.fetched_at), data.model_count)
        return data

    def fetch(self, now: datetime) -> ModelsDevData:
        """Fetch the external catalog and cache it; a catalog without built-in provider models is invalid data."""
        providers = fetch_catalog(self.url, timeout_s=self.timeout_s, transport=self.transport)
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
            write_document(self.cache_path, data, url=self.url)
        except OSError:
            logger.exception("could not write models.dev cache %s", self.cache_path)


def write_snapshot(path: Path | None = None, *, now: datetime, url: str = MODELS_DEV_URL) -> ModelsDevData:
    """Fetch the catalog and replace the bundled snapshot with the text models of ``SNAPSHOT_PROVIDERS``."""
    full = ModelsDevStore(cache_path=None, url=url).fetch(now)
    kept = {
        pid: p.model_copy(update={"models": {k: m for k, m in p.models.items() if text_model(m)}})
        for pid, p in full.providers.items()
        if pid in SNAPSHOT_PROVIDERS
    }
    data = ModelsDevData(providers=kept, fetched_at=now, origin="snapshot")
    target = path or Path(str(resources.files("fireside.llm.models") / SNAPSHOT_FILE))
    write_document(target, data, url=url)
    logger.info("models.dev snapshot written to %s: %d model(s)", target, data.model_count)
    return data
