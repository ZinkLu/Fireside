"""模型、花费与设置（30-contracts/01-rest-api.md §11，15-server.md §4.10）。"""

from __future__ import annotations

import logging
from typing import Any, Literal

from fastapi import APIRouter, Depends
from fireside_kernel.errors import ErrorCode, ProviderError, ValidationError
from fireside_llm import UsageQuery
from fireside_llm.config import RoutingConfig
from fireside_llm.routing import RoutingPolicy
from fireside_mediagen.config import MediaRoutingConfig
from fireside_mediagen.purposes import Modality
from fireside_mediagen.routing import MediaRoutingPolicy
from pydantic import ValidationError as PydanticValidationError

from fireside_server.config import PreferencesConfig
from fireside_server.container import Container
from fireside_server.deps import View, author_view, get_container, read, write
from fireside_server.dto import j

logger = logging.getLogger(__name__)
router = APIRouter(tags=["settings"])


def _dump(x: Any) -> Any:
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


@router.get("/media/models", operation_id="media_models")
async def media_models(
    modality: Modality | None = None,
    c: Container = Depends(get_container),
    _: View = Depends(author_view),
) -> list[dict[str, Any]]:
    return _model_rows(c.media_gateway.catalog.list(modality))


@router.get("/settings/providers", operation_id="settings_providers")
async def get_providers(c: Container = Depends(get_container), _: View = Depends(author_view)) -> dict[str, Any]:
    """文本与媒体提供方合并列出；同名合并，``kinds`` 标注（GET 只回掩码）。"""
    text = _dump(c.gateway.settings.get_masked())
    media = _dump(c.media_gateway.settings.get_masked())
    merged: dict[str, dict[str, Any]] = {}
    for kind, view in (("text", text), ("media", media)):
        for p in view.get("providers", []):
            name = p.get("name")
            cur = merged.setdefault(name, {**p, "kinds": []})
            cur["kinds"].append(kind)
            cur["has_key"] = bool(cur.get("has_key") or p.get("has_key"))
    return {"providers": list(merged.values())}


@router.put("/settings/providers", operation_id="settings_providers_update")
async def put_providers(
    body: dict[str, Any], c: Container = Depends(get_container), _: View = Depends(author_view)
) -> dict[str, Any]:
    """请求体不进日志（含明文密钥）。按 kinds 分发给两个网关的设置服务。"""
    providers = body.get("providers", [body] if "name" in body else [])
    for p in providers:
        kinds = p.get("kinds") or ["text", "media"]
        clean = {k: v for k, v in p.items() if k != "kinds"}
        if "text" in kinds:
            try:
                c.gateway.settings.put({"providers": [clean]})
            except (ValidationError, KeyError, ValueError):
                logger.debug("text provider settings rejected for %s", p.get("name"))
        if "media" in kinds:
            try:
                c.media_gateway.settings.put({"providers": [clean]})
            except (ValidationError, KeyError, ValueError):
                logger.debug("media provider settings rejected for %s", p.get("name"))
    logger.info("provider settings updated for %s", [p.get("name") for p in providers])
    return await get_providers(c, View(principal_id=None, is_guest=False, is_author=True))


@router.post("/settings/providers/{name}/test", operation_id="settings_providers_test")
async def test_provider(
    name: str, c: Container = Depends(get_container), _: View = Depends(author_view)
) -> dict[str, Any]:
    results: dict[str, Any] = {}
    for kind, svc in (("text", c.gateway.settings), ("media", c.media_gateway.settings)):
        try:
            results[kind] = _dump(svc.test(name))
        except Exception as exc:  # noqa: BLE001 - 未登记的提供方
            logger.debug("provider test %s/%s failed: %s", kind, name, exc)
    tested = [k for k, v in results.items() if v]
    ok = any(v.get("ok") for v in results.values() if isinstance(v, dict))
    if not ok:
        detail = next((v.get("detail") for v in results.values() if isinstance(v, dict)), "unreachable")
        raise ProviderError(ErrorCode.E_PROVIDER_UNAVAILABLE, "连不上这个服务", provider=name, detail=detail)
    first = next(v for v in results.values() if isinstance(v, dict) and v.get("ok"))
    return {"ok": True, "latency_ms": first.get("latency_ms"), "detail": first.get("detail"), "kinds_tested": tested}


def apply_routing(c: Any, data: dict[str, Any]) -> None:
    merged = {**c.config.llm.routing.model_dump(), **data}
    c.config.llm.routing = RoutingConfig.model_validate(merged)
    c.gateway.router.policy = RoutingPolicy.from_config(c.config.llm)


def apply_media_routing(c: Any, data: dict[str, Any]) -> None:
    merged = {**c.config.mediagen.routing.model_dump(), **data}
    c.config.mediagen.routing = MediaRoutingConfig.model_validate(merged)
    c.media_gateway.router.policy = MediaRoutingPolicy.from_config(c.config.mediagen)


@router.get("/settings/routing", operation_id="settings_routing")
async def get_routing(c: Container = Depends(get_container), _: View = Depends(author_view)) -> dict[str, Any]:
    p = c.gateway.router.policy
    return {
        "purpose_tier": {
            str(k.value if hasattr(k, "value") else k): str(v.value if hasattr(v, "value") else v)
            for k, v in p.purpose_tier.items()
        },
        "tier_model": {str(k.value if hasattr(k, "value") else k): v for k, v in p.tier_model.items()},
        "key_act_upgrade": sorted(str(x.value if hasattr(x, "value") else x) for x in p.key_act_upgrade),
        "prefer_local": p.prefer_local,
        "fallbacks": {k: list(v) for k, v in p.fallbacks.items()},
        "embed_model": p.embed_model,
        "force_model": p.force_model,
    }


@router.put("/settings/routing", operation_id="settings_routing_update")
async def put_routing(
    body: dict[str, Any], c: Container = Depends(get_container), view: View = Depends(author_view)
) -> dict[str, Any]:
    body = {k: v for k, v in body.items() if k in RoutingConfig.model_fields}
    try:
        apply_routing(c, body)
    except (PydanticValidationError, ValueError) as exc:
        raise ValidationError("路由表不合法", {"reason": str(exc)}) from exc
    for model_id in c.config.llm.routing.tier_model.values():
        if model_id and c.gateway.catalog.get(model_id) is None:
            raise ValidationError("档位指向的模型不在目录里", {"model": model_id})
    async with write(c) as u:
        await u.settings.put("routing", c.config.llm.routing.model_dump())
    return await get_routing(c, view)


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
    body: dict[str, Any], c: Container = Depends(get_container), _: View = Depends(author_view)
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
            import fireside_access as acc

            owner = await acc.ensure_owner(u)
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
    channel: str | None = None,
    branch: str | None = None,
    act: str | None = None,
    world: str | None = None,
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
