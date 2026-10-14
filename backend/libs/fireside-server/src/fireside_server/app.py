"""应用工厂（15-server.md §4）：``create_app(config)``。"""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import fireside_access as acc
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from fireside_kernel.context import request_id, trace_id
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.ids import new_id
from fireside_llm import llm_call_count

from fireside_server import problems
from fireside_server.config import FiresideConfig, load_settings
from fireside_server.container import Container
from fireside_server.deps import authenticate
from fireside_server.problems import problem
from fireside_server.realtime_protocol import contract_schemas
from fireside_server.routers import (
    access,
    acts,
    agents,
    authoring,
    channels,
    curation,
    health,
    insight,
    media,
    publications,
    realtime,
    settings,
    themes,
    timeline,
    transfer,
    voice,
    worlds,
)

logger = logging.getLogger(__name__)

API = "/api/v1"
_UNAUTH_PATHS = ("/api/v1/health", "/api/v1/invites/")


async def _apply_persisted_settings(c: Container) -> None:
    """settings 表里用户在界面上改过的设置（缺省模型、素材路由、全局运行引擎）；刷新、重启后仍在。"""
    from fireside_server.routers.agents import apply_agent_loop
    from fireside_server.routers.settings import apply_media_routing, apply_model_defaults

    await apply_model_defaults(c)
    await apply_agent_loop(c)
    media_routing = await c.repos.settings.get("media_routing")
    try:
        if media_routing:
            apply_media_routing(c, media_routing)
    except Exception:  # noqa: BLE001
        logger.warning("persisted routing settings ignored (invalid)", exc_info=True)


def create_app(
    config: FiresideConfig | None = None,
    *,
    container: Container | None = None,
    overrides: Mapping[type, object] | None = None,
) -> FastAPI:
    config = config or (container.config if container else load_settings())
    acc.startup_guard(config.server.bind, config.server.token)  # 非回环绑定且无口令 → 拒绝启动（AC-ACC-01）
    c = container or Container(config, overrides=overrides)
    static_dir = Path(config.server.static_dir) if config.server.static_dir else Path(__file__).parent / "static"
    c.static_dir = static_dir if static_dir.exists() else None

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None, None]:
        await c.start()  # 迁移、绑定数据库、恢复中断的推演
        await _apply_persisted_settings(c)
        logger.info("fireside server ready on %s:%d", config.server.bind, config.server.port)
        yield
        await c.shutdown()

    app = FastAPI(
        title="Fireside",
        version=health.VERSION,
        lifespan=lifespan,
        openapi_url=f"{API}/openapi.json",
        docs_url=f"{API}/docs",
        redoc_url=None,
    )
    app.state.container = c
    problems.install(app)
    app.middleware("http")(_RequestPipeline(c, config))
    _install_routers(app)
    _install_realtime_contract(app)
    _install_spa(app, c.static_dir)
    return app


def _install_realtime_contract(app: FastAPI) -> None:
    """WebSocket 消息不在 HTTP 路由里，OpenAPI 不会自己收录：把消息模型并入 components.schemas，供前端生成类型。"""
    build = app.openapi

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is not None:
            return app.openapi_schema
        schema = build()
        defined = schema.setdefault("components", {}).setdefault("schemas", {})
        for name, definition in contract_schemas().items():
            defined.setdefault(name, definition)
        return schema

    app.openapi = openapi  # type: ignore[method-assign] - FastAPI 文档推荐的扩展方式


class _RequestPipeline:
    """每个请求：trace id → 闸（API 鉴权、上传大小）→ 处理 → 回写诊断头。"""

    def __init__(self, c: Container, config: FiresideConfig) -> None:
        self.c, self.config = c, config

    async def __call__(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        tid = request.headers.get("X-Trace-Id") or new_id("dev")
        t1, t2 = trace_id.set(tid), request_id.set(new_id("dev"))
        calls_token = llm_call_count.set(0)
        try:
            path = request.url.path
            blocked = await self._gate(request, path)
            if blocked is not None:
                return blocked
            response = await call_next(request)
            self._decorate(request, response, path, tid)
            return response
        finally:
            llm_call_count.reset(calls_token)
            trace_id.reset(t1)
            request_id.reset(t2)

    async def _gate(self, request: Request, path: str) -> Response | None:
        """请求进入路由前的闸：鉴权失败或上传超限 → 直接回错误。"""
        if path.startswith(API) and not any(path.startswith(p) for p in _UNAUTH_PATHS):
            denied = await self._authenticate(request)
            if denied is not None:
                return denied
        if self._too_large(request, path):
            return problem(ErrorCode.E_PAYLOAD_TOO_LARGE, "上传超过大小限制")
        return None

    async def _authenticate(self, request: Request) -> Response | None:
        host = request.client.host if request.client else ""
        try:
            auth = await authenticate(self.c, authorization=request.headers.get("Authorization"), host=host)
        except DomainError as exc:
            return problem(exc.code, exc.message)
        request.state.principal = auth.principal
        request.state.session = auth.session
        request.state.bound_seat_id = auth.session.bound_seat_id if auth.session else None
        return None

    def _too_large(self, request: Request, path: str) -> bool:
        length = request.headers.get("content-length")
        if not (length and length.isdigit()):
            return False
        server, media = self.config.server, self.config.media
        limit = (media.max_upload_mb if "/media" in path else server.max_upload_mb) * 1024 * 1024
        return int(length) > limit + 64 * 1024

    def _decorate(self, request: Request, response: Response, path: str, tid: str) -> None:
        response.headers["X-Trace-Id"] = tid
        is_api = path.startswith(API)
        if self.config.server.expose_llm_calls_header and is_api:
            response.headers["X-LLM-Calls"] = str(llm_call_count.get())
        if is_api and request.method != "GET":
            logger.info("%s %s → %s", request.method, path, response.status_code)


def _install_routers(app: FastAPI) -> None:
    for r in (
        health.router,
        worlds.router,
        worlds.facts_router,
        channels.router,
        themes.router,
        timeline.router,
        acts.router,
        acts.sub_router,
        curation.router,
        insight.router,
        agents.router,
        authoring.router,
        transfer.router,
        publications.router,
        # settings 的 /media/models 要先于 media 的 /media/{asset_id} 注册，否则 models 会被当成素材 id。
        settings.router,
        media.router,
        voice.router,
        access.router,
        realtime.router,
    ):
        app.include_router(r, prefix=API)

    @app.api_route(API + "/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    async def api_not_found(rest: str) -> Response:
        return problem(ErrorCode.E_NOT_FOUND, f"没有这个接口：/{rest}")


def _install_spa(app: FastAPI, static_dir: Path | None) -> None:
    """托管构建好的前端（没有构建产物时只回一句提示）。"""
    if static_dir is not None and (static_dir / "assets").exists():
        app.mount("/assets", StaticFiles(directory=static_dir / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str) -> Response:
        if static_dir is None:
            return PlainTextResponse("Fireside 后端在运行。前端由 Vite 独立运行：cd frontend && pnpm dev")
        target = static_dir / path
        if path and target.is_file() and static_dir in target.resolve().parents:
            return FileResponse(target)
        return FileResponse(static_dir / "index.html", headers={"Cache-Control": "no-cache"})


def openapi_document(app: FastAPI) -> dict[str, Any]:
    return app.openapi()
