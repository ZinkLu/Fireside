"""Workspace preferences and provider settings."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from fireside_kernel.errors import ErrorCode, ProviderError
from pydantic import BaseModel, Field

from fireside.access.config import PreferencesConfig
from fireside.access.service.workspace import WorkspaceSettingsService
from fireside.bootstrap.config import save_provider_settings
from fireside.llm.config import ModelDefaults
from fireside.models.ids import GameId, SeatId, WorldId
from fireside.models.llm import ProviderUpdate, UsageQuery, UsageRecord
from fireside.server.container import ServerContainer
from fireside.server.deps import get_container, owner_only, read, write
from fireside.server.dto import j

logger = logging.getLogger(__name__)
router = APIRouter(tags=["settings"], dependencies=[Depends(owner_only)])

MODEL_DEFAULTS_KEY = "model_defaults"


class ModelCatalogOut(BaseModel):
    origin: Literal["snapshot", "cache"] = Field(
        description="Catalog origin: bundled snapshot or locally refreshed cache"
    )
    fetched_at: datetime | None = Field(description="Time the catalog was fetched from models.dev")
    url: str = Field(description="Catalog source")
    models: int = Field(description="Number of text models in the catalog")


class ModelDefaultsOut(BaseModel):
    configured: ModelDefaults = Field(description="Saved default models (empty for automatic selection)")
    effective: ModelDefaults = Field(description="Effective models for each slot")
    forced: str | None = Field(None, description="Forced model set by FIRESIDE_MODEL")


class ProviderIn(ProviderUpdate):
    name: str = Field(min_length=1, max_length=120)


class ProvidersIn(BaseModel):
    providers: list[ProviderIn] = Field(min_length=1)


class PolicyOut(BaseModel):
    test_model: bool
    max_upload_mb: float


def _model_catalog(c: ServerContainer) -> ModelCatalogOut:
    s = c.gateway.catalog.models_dev_status()
    return ModelCatalogOut(
        origin="cache" if s.origin == "cache" else "snapshot", fetched_at=s.fetched_at, url=s.url, models=s.models
    )


def _model_defaults(c: ServerContainer) -> ModelDefaultsOut:
    r = c.gateway.router
    return ModelDefaultsOut(configured=r.policy.defaults, effective=r.effective_defaults(), forced=r.policy.force_model)


async def apply_model_defaults(c: ServerContainer) -> None:
    """Apply persisted defaults to the gateway."""
    stored = await c.repos.settings.get_model(MODEL_DEFAULTS_KEY, ModelDefaults)
    if stored is not None:
        c.gateway.router.set_defaults(stored)


@router.get("/models", operation_id="settings_models")
async def models(c: ServerContainer = Depends(get_container)) -> list[dict[str, Any]]:
    return [{**j(spec), "availability": j(av)} for spec, av in c.gateway.catalog.list()]


@router.get("/settings/model-catalog", operation_id="settings_model_catalog")
async def get_model_catalog(c: ServerContainer = Depends(get_container)) -> ModelCatalogOut:
    """Return cached catalog metadata."""
    return _model_catalog(c)


@router.post("/settings/model-catalog/refresh", operation_id="settings_model_catalog_refresh")
async def refresh_model_catalog(c: ServerContainer = Depends(get_container)) -> ModelCatalogOut:
    """Refresh the catalog from its configured source."""
    await c.gateway.catalog.refresh_models_dev()
    return _model_catalog(c)


@router.get("/settings/providers", operation_id="settings_providers")
async def get_providers(c: ServerContainer = Depends(get_container)) -> dict[str, Any]:
    return c.gateway.settings.get_masked().to_dict()


@router.put("/settings/providers", operation_id="settings_providers_update")
async def put_providers(body: ProvidersIn, c: ServerContainer = Depends(get_container)) -> dict[str, Any]:
    """Persist updated provider settings."""
    update = {"providers": {p.name.strip(): p.model_dump(exclude={"name"}, exclude_unset=True) for p in body.providers}}
    async with c.provider_settings_lock:
        c.gateway.settings.put(update)
        await asyncio.to_thread(save_provider_settings, c.config)
    logger.info("provider settings updated for %s", list(update["providers"]))
    return c.gateway.settings.get_masked().to_dict()


@router.post("/settings/providers/{name}/test", operation_id="settings_providers_test")
async def test_provider(name: str, c: ServerContainer = Depends(get_container)) -> dict[str, Any]:
    availability = await c.gateway.settings.test(name)
    if not availability.ok:
        raise ProviderError(
            ErrorCode.E_PROVIDER_UNAVAILABLE, "Provider connection failed", provider=name, detail=availability.detail
        )
    return {"ok": True, "latency_ms": availability.latency_ms, "detail": availability.detail}


@router.get("/settings/model-defaults", operation_id="settings_model_defaults")
async def get_model_defaults(c: ServerContainer = Depends(get_container)) -> ModelDefaultsOut:
    """Read the effective and configured model defaults."""
    return _model_defaults(c)


@router.put("/settings/model-defaults", operation_id="settings_model_defaults_update")
async def put_model_defaults(body: ModelDefaults, c: ServerContainer = Depends(get_container)) -> ModelDefaultsOut:
    if body.default:
        c.gateway.require_tool_model(body.default)  # AI hosting and authoring run on the default slot's tools.
    if body.cheap:
        c.gateway.catalog.require(body.cheap)  # Judgments and summaries call no tools.
    async with write(c):
        await (await c.load(WorkspaceSettingsService)).save(MODEL_DEFAULTS_KEY, body)
    c.gateway.router.set_defaults(body)
    return _model_defaults(c)


@router.get("/settings/preferences", operation_id="settings_preferences")
async def get_preferences(c: ServerContainer = Depends(get_container)) -> PreferencesConfig:
    async with read(c):
        return await (await c.load(WorkspaceSettingsService)).preferences(c.config.preferences)


@router.put("/settings/preferences", operation_id="settings_preferences_update")
async def put_preferences(
    body: dict[str, Any],  # Validate the merged preferences after applying the partial update.
    c: ServerContainer = Depends(get_container),
) -> PreferencesConfig:
    async with write(c):
        return await (await c.load(WorkspaceSettingsService)).update_preferences(c.config.preferences, body)


@router.get("/settings/policy", operation_id="settings_policy")
async def policy(c: ServerContainer = Depends(get_container)) -> PolicyOut:
    return PolicyOut(test_model=c.config.llm.model == "test", max_upload_mb=c.config.media.max_upload_mb)


@router.get("/usage", operation_id="settings_usage")
async def usage(
    world: WorldId | None = None,
    game: GameId | None = None,
    seat: SeatId | None = None,
    job: str | None = None,
    period: Literal["week", "month"] | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    c: ServerContainer = Depends(get_container),
) -> dict[str, Any]:
    since = None
    if period == "month":
        since = c.clock.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    elif period == "week":
        since = c.clock.now() - timedelta(days=7)
    query = UsageQuery(world_id=world, game_id=game, seat_id=seat, job_id=job, since=since)
    async with read(c) as u:
        aggregate = await u.usage.aggregate(query)
        records: list[UsageRecord] = await u.usage.list(query, limit=limit)
    return {**aggregate.model_dump(), "records": j(records)}
