"""Read, fetch and store the models.dev catalog of model providers, prices and limits.

``fetch_catalog`` reads the live ``api.json``. A snapshot document records a catalog with its source and fetch time;
``dump_document`` writes one line per model so that a refreshed snapshot diffs cleanly.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import httpx
from fireside_kernel.clock import iso, parse_iso
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from fireside_llmkit.http import guarded, raise_for_status

logger = logging.getLogger(__name__)

MODELS_DEV_URL = "https://models.dev/api.json"
#: The provider name that fetch failures carry.
SOURCE_NAME = "models.dev"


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


def read_document(path: Path, *, origin: str) -> ModelsDevData:
    """Read a snapshot document; raises ``OSError`` or ``ValueError``."""
    return parse_document(json.loads(path.read_text(encoding="utf-8")), origin=origin)


def write_document(path: Path, data: ModelsDevData, *, url: str = MODELS_DEV_URL) -> None:
    """Replace a snapshot document atomically, creating its directory; raises ``OSError``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(dump_document(data, url=url), encoding="utf-8")
    os.replace(tmp, path)


def fetch_catalog(
    url: str = MODELS_DEV_URL, *, timeout_s: float = 30.0, transport: httpx.BaseTransport | None = None
) -> dict[str, DevProvider]:
    """Fetch and parse the live catalog, following redirects.

    A failed request raises a provider failure named ``SOURCE_NAME``; a body that is not a JSON object raises
    ``ValueError``. The body is read in full: there is no size limit.
    """
    with httpx.Client(timeout=timeout_s, transport=transport, follow_redirects=True) as client:
        resp = guarded(SOURCE_NAME, lambda: client.get(url, headers={"accept": "application/json"}))
        raise_for_status(resp, SOURCE_NAME)
        raw = resp.json()
    return parse_providers(raw)


def text_model(m: DevModel) -> bool:
    """Recognize a text-capable model."""
    if m.type == "reranking":
        return False
    output = set(m.modalities.output) if m.modalities else set()
    return output <= {"text"}


def embedding_model(m: DevModel) -> bool:
    return m.type == "embedding" or "embedding" in (m.family or "") or "embedding" in m.id


__all__ = [
    "MODELS_DEV_URL",
    "SOURCE_NAME",
    "DevCost",
    "DevLimit",
    "DevModalities",
    "DevModel",
    "DevProvider",
    "ModelsDevData",
    "dump_document",
    "embedding_model",
    "fetch_catalog",
    "parse_document",
    "parse_providers",
    "read_document",
    "text_model",
    "write_document",
]
