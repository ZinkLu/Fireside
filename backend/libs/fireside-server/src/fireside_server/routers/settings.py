"""模型、花费与设置（30-contracts/01-rest-api.md §11，15-server.md §4.10）。"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, Depends
from fireside_kernel.errors import ErrorCode, ProviderError, ValidationError
from fireside_kernel.ids import ActId, BranchId, ChannelId, WorldId
from fireside_llm import ModelDefaults, UsageQuery
from fireside_llm.settings import ProviderUpdate
from fireside_mediagen.config import MediaRoutingConfig
from fireside_mediagen.purposes import Modality
from fireside_mediagen.routing import MediaRoutingPolicy
from pydantic import BaseModel, Field
from pydantic import ValidationError as PydanticValidationError

from fireside_server.config import PreferencesConfig, save_provider_settings
from fireside_server.container import Container
from fireside_server.deps import View, author_view, get_container, read, view_resolver_service, write
from fireside_server.dto import j

if TYPE_CHECKING:
    from fireside_access.application import ViewResolverService

logger = logging.getLogger(__name__)
router = APIRouter(tags=["settings"])


def _dump(x: object) -> dict[str, Any]:
    if hasattr(x, "to_dict"):
        return x.to_dict()
    if hasattr(x, "model_dump"):
        return x.model_dump()
    return j(x)


def _model_rows(pairs: list[tuple[Any, Any]]) -> list[dict[str, Any]]:
    return [{**j(spec), "availability": j(av)} for spec, av in pairs]


@router.get("/models", operation_id="settings_models")
async def models(c: Container = Depends(get_container), _: View = Depends(author_view)) -> list[dict[str, Any]]:
    return _model_rows(c.gateway.catalog.list())


class ModelCatalogOut(BaseModel):
    origin: Literal["snapshot", "cache"] = Field(
        description="snapshot = 随发行版附带的 models.dev 快照；cache = 在设置页手动更新过"
    )
    fetched_at: datetime | None = Field(description="模型资料取自 models.dev 的时间")
    url: str = Field(description="模型资料来源")
    models: int = Field(description="目录里的文本模型数")


def _model_catalog(c: Container) -> ModelCatalogOut:
    s = c.gateway.catalog.models_dev_status()
    return ModelCatalogOut(
        origin="cache" if s.origin == "cache" else "snapshot", fetched_at=s.fetched_at, url=s.url, models=s.models
    )


@router.get("/settings/model-catalog", operation_id="settings_model_catalog")
async def get_model_catalog(c: Container = Depends(get_container), _: View = Depends(author_view)) -> ModelCatalogOut:
    """文本模型目录的资料来历（价格、上下文与能力来自 models.dev）。"""
    return _model_catalog(c)


@router.post("/settings/model-catalog/refresh", operation_id="settings_model_catalog_refresh")
async def refresh_model_catalog(
    c: Container = Depends(get_container), _: View = Depends(author_view)
) -> ModelCatalogOut:
    """从 models.dev 拉取最新模型资料：一次公开 GET，不带任何用户数据；失败时目录保持不变（E_PROVIDER_UNAVAILABLE）。"""
    await c.gateway.catalog.refresh_models_dev()
    return _model_catalog(c)


@router.get("/media/models", operation_id="media_models")
async def media_models(
    modality: Modality | None = None,
    c: Container = Depends(get_container),
    _: View = Depends(author_view),
) -> list[dict[str, Any]]:
    return _model_rows(c.media_gateway.catalog.list(modality))


@router.get("/settings/providers", operation_id="settings_providers")
async def get_providers(c: Container = Depends(get_container), _: View = Depends(author_view)) -> dict[str, Any]:
    """同名同端点合并；不同端点按类型保留，避免保存媒体配置覆盖文字端点。"""
    text = _dump(c.gateway.settings.get_masked())
    media = _dump(c.media_gateway.settings.get_masked())
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for kind, view in (("text", text), ("media", media)):
        for p in view.get("providers", []):
            name = p.get("name")
            endpoint = (p.get("base_url") or "").rstrip("/")
            cur = merged.setdefault((name, endpoint), {**p, "kinds": []})
            cur["kinds"].append(kind)
            if p.get("has_key") and not cur.get("has_key"):
                cur["key_masked"], cur["key_source"] = p.get("key_masked"), p.get("key_source")
            cur["has_key"] = bool(cur.get("has_key") or p.get("has_key"))
            if cur.get("kind") == "openai_compatible" and p.get("kind") not in ("openai_compatible", "comfyui"):
                cur["kind"] = p.get("kind")
    return {"providers": list(merged.values())}


def _provider_update(provider: object, existing_kinds: dict[str, list[str]]) -> tuple[str, list[str], dict[str, Any]]:
    if not isinstance(provider, dict):
        raise ValidationError("服务配置必须是对象")
    name = provider.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("请填写服务名称")
    name = name.strip()
    kinds = provider.get("kinds") or existing_kinds.get(name)
    if kinds is None:
        kinds = ["media"] if name.startswith("comfyui:") else ["text"]
    if not isinstance(kinds, list) or any(kind not in ("text", "media") for kind in kinds):
        raise ValidationError("服务类型必须是文本或图像与音频")
    try:
        clean = ProviderUpdate.model_validate(provider).model_dump(exclude_unset=True)
    except PydanticValidationError:
        raise ValidationError("服务地址或 API 密钥的格式不正确") from None
    return name, kinds, clean


@router.put("/settings/providers", operation_id="settings_providers_update")
async def put_providers(
    body: dict[str, Any], c: Container = Depends(get_container), _: View = Depends(author_view)
) -> dict[str, Any]:
    """请求体不进日志（含明文密钥）。按 kinds 分发给两个网关的设置服务。"""
    providers = body.get("providers", [body] if "name" in body else [])
    if not isinstance(providers, list) or not providers:
        raise ValidationError("请提供至少一项服务配置")
    current = await get_providers(c, _)
    existing_kinds: dict[str, list[str]] = {}
    for provider in current["providers"]:
        known = existing_kinds.setdefault(provider["name"], [])
        known.extend(kind for kind in provider["kinds"] if kind not in known)
    # 先校验整个请求，再写入；异常中不回显请求体，避免泄漏明文密钥。
    updates = [_provider_update(provider, existing_kinds) for provider in providers]
    async with c.provider_settings_lock:
        for name, kinds, clean in updates:
            update = {"providers": {name: clean}}
            if "text" in kinds:
                c.gateway.settings.put(update)
            if "media" in kinds:
                c.media_gateway.settings.put(update)
            # Same-name services share a SecretsStore key. Refresh the other
            # adapter's credentials without copying this row's endpoint to it.
            secret_update = {key: clean[key] for key in ("api_key", "clear_key") if key in clean}
            if secret_update:
                shared_update = {"providers": {name: secret_update}}
                known = existing_kinds.get(name, [])
                if "text" in known and "text" not in kinds:
                    c.gateway.settings.put(shared_update)
                if "media" in known and "media" not in kinds:
                    c.media_gateway.settings.put(shared_update)
        await asyncio.to_thread(save_provider_settings, c.config)
    logger.info("provider settings updated for %s", [name for name, _, _ in updates])
    return await get_providers(c, View(principal_id=None, is_guest=False, is_author=True))


@router.post("/settings/providers/{name}/test", operation_id="settings_providers_test")
async def test_provider(
    name: str,
    kind: Literal["text", "media"] | None = None,
    c: Container = Depends(get_container),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    results: dict[str, Any] = {}
    for service_kind, svc in (("text", c.gateway.settings), ("media", c.media_gateway.settings)):
        if kind is not None and service_kind != kind:
            continue
        try:
            results[service_kind] = _dump(await svc.test(name))
        except Exception as exc:  # noqa: BLE001 - 未登记的提供方
            logger.debug("provider test %s/%s failed: %s", service_kind, name, exc)
    tested = [k for k, v in results.items() if v]
    ok = any(v.get("ok") for v in results.values() if isinstance(v, dict))
    if not ok:
        detail = next((v.get("detail") for v in results.values() if isinstance(v, dict)), "unreachable")
        raise ProviderError(ErrorCode.E_PROVIDER_UNAVAILABLE, "连不上这个服务", provider=name, detail=detail)
    first = next(v for v in results.values() if isinstance(v, dict) and v.get("ok"))
    return {
        "ok": True,
        "latency_ms": first.get("latency_ms"),
        "detail": first.get("detail"),
        "kinds_tested": tested,
        "results": results,
    }


def apply_media_routing(c: Container, data: dict[str, Any]) -> None:
    merged = {**c.config.mediagen.routing.model_dump(), **data}
    c.config.mediagen.routing = MediaRoutingConfig.model_validate(merged)
    c.media_gateway.router.policy = MediaRoutingPolicy.from_config(c.config.mediagen)


class ModelDefaultsOut(BaseModel):
    configured: ModelDefaults = Field(description="设置页里存的默认模型（空 = 自动）")
    effective: ModelDefaults = Field(description="各槽位此刻实际会用的模型（空 = 没有可用的）")
    forced: str | None = Field(None, description="开发或流水线强制的模型（FIRESIDE_MODEL）；设了就压过一切")


MODEL_DEFAULTS_KEY = "model_defaults"


async def apply_model_defaults(c: Container) -> None:
    """启动时把存过的缺省模型交给网关。"""
    stored = await c.repos.settings.get_model(MODEL_DEFAULTS_KEY, ModelDefaults)
    if stored is not None:
        c.gateway.router.set_defaults(stored)


def _model_defaults(c: Container) -> ModelDefaultsOut:
    r = c.gateway.router
    return ModelDefaultsOut(configured=r.policy.defaults, effective=r.effective_defaults(), forced=r.policy.force_model)


@router.get("/settings/model-defaults", operation_id="settings_model_defaults")
async def get_model_defaults(c: Container = Depends(get_container), _: View = Depends(author_view)) -> ModelDefaultsOut:
    """没有 Agent 指定模型时用的缺省模型（D-057：llm 层只管提供方与密钥，模型在这里与 Agent 页面上选）。"""
    return _model_defaults(c)


@router.put("/settings/model-defaults", operation_id="settings_model_defaults_update")
async def put_model_defaults(
    body: ModelDefaults, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> ModelDefaultsOut:
    for model_id in (body.default, body.cheap, body.embed):
        if model_id:
            c.gateway.catalog.require(model_id)  # 认不出的模型 id → E_VALIDATION
    async with write(c) as u:
        await u.settings.put_model(MODEL_DEFAULTS_KEY, body)
    c.gateway.router.set_defaults(body)
    return _model_defaults(c)


@router.get("/settings/media-routing", operation_id="settings_media_routing")
async def get_media_routing(c: Container = Depends(get_container), _: View = Depends(author_view)) -> dict[str, Any]:
    return c.config.mediagen.routing.model_dump()


@router.put("/settings/media-routing", operation_id="settings_media_routing_update")
async def put_media_routing(
    body: dict[str, Any], c: Container = Depends(get_container), _: View = Depends(author_view)
) -> dict[str, Any]:
    body = {k: v for k, v in body.items() if k in MediaRoutingConfig.model_fields}
    try:
        apply_media_routing(c, body)
    except (PydanticValidationError, ValueError) as exc:
        raise ValidationError("生成路由不合法", {"reason": str(exc)}) from exc
    for model_id in c.config.mediagen.routing.purpose_model.values():
        if model_id and c.media_gateway.catalog.get(model_id) is None:
            raise ValidationError("用途指向的模型不在目录里", {"model": model_id})
    async with write(c) as u:
        await u.settings.put("media_routing", c.config.mediagen.routing.model_dump())
    return c.config.mediagen.routing.model_dump()


@router.get("/settings/preferences", operation_id="settings_preferences")
async def get_preferences(c: Container = Depends(get_container)) -> dict[str, Any]:
    async with read(c) as u:
        stored = await u.settings.get("preferences", {}) or {}
    return {**c.config.preferences.model_dump(), **stored}


@router.put("/settings/preferences", operation_id="settings_preferences_update")
async def put_preferences(
    body: dict[str, Any],
    c: Container = Depends(get_container),
    views: ViewResolverService = Depends(view_resolver_service),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    async with write(c) as u:
        cur = {**c.config.preferences.model_dump(), **(await u.settings.get("preferences", {}) or {})}
        merged = {**cur, **{k: v for k, v in body.items() if k in PreferencesConfig.model_fields}}
        try:
            PreferencesConfig.model_validate(merged)
        except PydanticValidationError as exc:
            raise ValidationError("偏好不合法", {"reason": str(exc)}) from exc
        await u.settings.put("preferences", merged)
        if body.get("display_name") or "avatar_ref" in body:
            owner = await views.ensure_owner()
            from dataclasses import replace

            await u.principals.save(
                replace(
                    owner,
                    display_name=merged.get("display_name") or owner.display_name,
                    avatar_ref=merged.get("avatar_ref"),
                )
            )
    return merged


@router.get("/settings/policy", operation_id="settings_policy")
async def policy(c: Container = Depends(get_container)) -> dict[str, Any]:
    p = c.config.policy
    return {
        "import": {"allow_pdf": c.config.import_.allow_pdf},
        "parallel_limit": p.parallel_limit,
        "quote_before_run": p.quote_before_run,
        "trpg_enabled": p.trpg_enabled,
        "media": {
            "generation_enabled": p.media_generation_enabled,
            "max_upload_mb": c.config.media.max_upload_mb,
            "max_active_generations": c.config.media.max_active_generations,
        },
        "test_model": c.config.llm.model == "test",
    }


@router.get("/usage", operation_id="settings_usage")
async def usage(
    channel: ChannelId | None = None,
    branch: BranchId | None = None,
    act: ActId | None = None,
    world: WorldId | None = None,
    job: str | None = None,
    modality: Literal["text", "image", "audio", "embedding"] | None = None,
    period: str | None = None,
    limit: int = 50,
    c: Container = Depends(get_container),
    _: View = Depends(author_view),
) -> dict[str, Any]:
    from datetime import timedelta

    since = None
    if period == "month":
        since = c.clock.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    elif period == "week":
        since = c.clock.now() - timedelta(days=7)
    query = UsageQuery(
        channel_id=channel or None,
        branch_id=branch or None,
        act_id=act or None,
        world_id=world or None,
        job_id=job or None,
        modality=modality or None,
        since=since,
    )
    async with read(c) as u:
        agg = await u.usage.aggregate(query)
        records = await u.usage.list(query, limit=limit)
    return {**_dump(agg), "records": j(records)}
