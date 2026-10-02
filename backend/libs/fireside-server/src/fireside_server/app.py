"""应用工厂（15-server.md §4）：``create_app(config)``。"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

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
from fireside_server.problems import problem
from fireside_server.routers import (
    access,
    acts,
    agents,
    channels,
    curation,
    health,
    insight,
    media,
    settings,
    stream,
    timeline,
    transfer,
    worlds,
)

logger = logging.getLogger(__name__)

API = "/api/v1"
_LOOPBACK = {"127.0.0.1", "::1", "localhost", "testclient"}
_UNAUTH_PATHS = ("/api/v1/health", "/api/v1/invites/")


def _apply_persisted_settings(c: Container) -> None:
    """settings 表里用户改过的路由覆盖 YAML（界面改动刷新后仍在）。"""
    from fireside_server.routers.settings import apply_media_routing, apply_routing

    with c.uow(readonly=True) as u:
        routing = u.settings.get("routing")
        media_routing = u.settings.get("media_routing")
    try:
        if routing:
            apply_routing(c, routing)
        if media_routing:
            apply_media_routing(c, media_routing)
    except Exception:  # noqa: BLE001
        logger.warning("persisted routing settings ignored (invalid)", exc_info=True)


def create_app(
    config: FiresideConfig | None = None, *, container: Container | None = None, overrides: dict[str, Any] | None = None
) -> FastAPI:
    config = config or (container.config if container else load_settings())
    import fireside_access as acc

    acc.startup_guard(config.server.bind, config.server.token)  # 非回环绑定且无口令 → 拒绝启动（AC-ACC-01）
    c = container or Container(config, overrides=overrides)
    static_dir = Path(config.server.static_dir) if config.server.static_dir else Path(__file__).parent / "static"
    c.static_dir = static_dir if static_dir.exists() else None  # type: ignore[attr-defined]

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        c.recover()
        _apply_persisted_settings(c)
        logger.info("fireside server ready on %s:%d", config.server.bind, config.server.port)
        yield
        c.shutdown()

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

    @app.middleware("http")
    async def pipeline(request: Request, call_next: Any) -> Response:
        tid = request.headers.get("X-Trace-Id") or new_id("dev")
        t1, t2 = trace_id.set(tid), request_id.set(new_id("dev"))
        calls_token = llm_call_count.set(0)
        try:
            path = request.url.path
            if path.startswith(API) and not any(path.startswith(p) for p in _UNAUTH_PATHS):
                host = request.client.host if request.client else ""
                try:
                    with c.uow() as u:
                        auth = acc.authenticate(
                            u,
                            authorization=request.headers.get("Authorization"),
                            remote_is_loopback=host in _LOOPBACK,
                            token=config.server.token,
                        )
                        u.commit()
                except DomainError as exc:
                    return problem(exc.code, exc.message)
                request.state.principal = auth.principal
                request.state.session = getattr(auth, "session", None)
                request.state.bound_seat_id = getattr(getattr(auth, "session", None), "bound_seat_id", None)
            length = request.headers.get("content-length")
            if length and length.isdigit():
                limit = (config.media.max_upload_mb if "/media" in path else config.server.max_upload_mb) * 1024 * 1024
                if int(length) > limit + 64 * 1024:
                    return problem(ErrorCode.E_PAYLOAD_TOO_LARGE, "上传超过大小限制")
            response = await call_next(request)
            response.headers["X-Trace-Id"] = tid
            if config.server.expose_llm_calls_header and path.startswith(API) and "/stream" not in path:
                response.headers["X-LLM-Calls"] = str(llm_call_count.get())
            if path.startswith(API) and request.method != "GET":
                logger.info("%s %s → %s", request.method, path, response.status_code)
            return response
        finally:
            llm_call_count.reset(calls_token)
            trace_id.reset(t1)
            request_id.reset(t2)

    for r in (
        health.router,
        worlds.router,
        worlds.facts_router,
        channels.router,
        timeline.router,
        acts.router,
        acts.sub_router,
        curation.router,
        insight.router,
        agents.router,
        transfer.router,
        media.router,
        settings.router,
        access.router,
        stream.router,
    ):
        app.include_router(r, prefix=API)

    @app.api_route(API + "/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    async def api_not_found(rest: str) -> Response:
        return problem(ErrorCode.E_NOT_FOUND, f"没有这个接口：/{rest}")

    if c.static_dir is not None and (c.static_dir / "assets").exists():  # type: ignore[attr-defined]
        app.mount("/assets", StaticFiles(directory=c.static_dir / "assets"), name="assets")  # type: ignore[attr-defined]

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str) -> Response:
        if c.static_dir is None:  # type: ignore[attr-defined]
            return PlainTextResponse("Fireside 后端在运行。前端由 Vite 独立运行：cd frontend && pnpm dev")
        target = c.static_dir / path  # type: ignore[attr-defined]
        if path and target.is_file() and c.static_dir in target.resolve().parents:  # type: ignore[attr-defined]
            return FileResponse(target)
        return FileResponse(c.static_dir / "index.html", headers={"Cache-Control": "no-cache"})  # type: ignore[attr-defined]

    return app


def openapi_document(app: FastAPI) -> dict[str, Any]:
    return app.openapi()
