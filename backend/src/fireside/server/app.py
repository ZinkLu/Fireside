"""FastAPI application, middleware and lifecycle."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, override

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from fireside_kernel.context import request_id, trace_id
from fireside_kernel.errors import DomainError, ErrorCode
from fireside_kernel.ids import new_id
from starlette.exceptions import HTTPException
from starlette.types import Message, Scope

from fireside.access.startup_guard import startup_guard
from fireside.bootstrap.config import FiresideConfig, load_settings
from fireside.llm.counters import llm_call_count
from fireside.samples.service.installs import SampleService
from fireside.server import problems
from fireside.server.container import ServerContainer
from fireside.server.deps import AuthRateLimited, authenticate, write
from fireside.server.guards import host_allowed, request_origin_ok
from fireside.server.problems import problem
from fireside.server.realtime_protocol import contract_schemas
from fireside.server.routers import (
    access,
    agents,
    authoring,
    games,
    health,
    markdown,
    media,
    modules,
    realtime,
    rules,
    settings,
    worlds,
)

logger = logging.getLogger(__name__)

API = "/api/v1"
#: Image renditions are addressed by content digest, which is their capability, so they need no credentials.
_IMAGE_PATHS = API + media.IMAGE_PATH
_UNAUTH_PATHS = ("/api/v1/health", _IMAGE_PATHS)
#: Vite names every built asset after its content hash.
_HASHED_ASSET_CACHE_CONTROL = "public, max-age=31536000, immutable"
#: Guests may preview or claim invitations without signing in. Listing and revocation require the owner.
_PREVIEW_PATH = re.compile(r"^/api/v1/invites/[^/]+$")
_CLAIM_PATH = re.compile(r"^/api/v1/invites/[^/]+/claim$")


def _is_public_invite_request(method: str, path: str) -> bool:
    return (method == "GET" and _PREVIEW_PATH.match(path) is not None) or (
        method == "POST" and _CLAIM_PATH.match(path) is not None
    )


async def _apply_persisted_settings(c: ServerContainer) -> None:
    """Apply saved settings to the running gateway and agent host."""
    from fireside.server.routers.agents import apply_agent_loop
    from fireside.server.routers.settings import apply_model_defaults

    await apply_model_defaults(c)
    await apply_agent_loop(c)


async def _purge_sessions(c: ServerContainer) -> None:
    """Purge expired guest sessions in a short transaction."""
    from fireside.access.service.invites import InviteService

    try:
        async with write(c):
            await (await c.load(InviteService)).purge_expired_sessions()
    except Exception:  # noqa: BLE001 - Cleanup failure should not prevent startup.
        logger.exception("session purge failed")


async def _purge_sessions_daily(c: ServerContainer) -> None:
    while True:
        await asyncio.sleep(24 * 3600)
        await _purge_sessions(c)


def create_app(
    config: FiresideConfig | None = None,
    *,
    container: ServerContainer | None = None,
    overrides: Mapping[type, object] | None = None,
) -> FastAPI:
    config = config or (container.config if container else load_settings())
    # Refuse to listen beyond loopback without credentials.
    startup_guard(config.server.bind, config.access.token or config.server.token)
    c = container or ServerContainer(config, overrides=overrides)
    static_dir = config.server.static_path
    c.static_dir = static_dir if static_dir.exists() else None

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None, None]:
        await c.start()
        await (await c.load(SampleService)).upgrade_installed()
        await _apply_persisted_settings(c)
        await _purge_sessions(c)
        purge_task = asyncio.create_task(_purge_sessions_daily(c), name="fireside-session-purge")
        logger.info("fireside server ready on %s:%d", config.server.bind, config.server.port)
        try:
            yield
        finally:
            purge_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await purge_task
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
    """Publish WebSocket message schemas alongside the HTTP API."""
    build = app.openapi

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is not None:
            return app.openapi_schema
        schema = build()
        defined = schema.setdefault("components", {}).setdefault("schemas", {})
        for name, definition in contract_schemas().items():
            defined.setdefault(name, definition)
        return schema

    app.openapi = openapi  # type: ignore[method-assign] - FastAPI supports replacing the OpenAPI generator.


class _RequestPipeline:
    """Apply request authentication, size limits and response headers."""

    def __init__(self, c: ServerContainer, config: FiresideConfig) -> None:
        self.c, self.config = c, config

    async def __call__(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        tid = request.headers.get("X-Trace-Id") or new_id("dev")
        t1, t2 = trace_id.set(tid), request_id.set(new_id("dev"))
        calls_token = llm_call_count.set(0)
        try:
            path = request.url.path
            blocked = await self._gate(request, path)
            if blocked is not None:
                _never_cache_image_errors(path, blocked)
                return blocked
            response = await call_next(request)
            self._decorate(request, response, path, tid)
            return response
        finally:
            llm_call_count.reset(calls_token)
            trace_id.reset(t1)
            request_id.reset(t2)

    async def _gate(self, request: Request, path: str) -> Response | None:
        """Validate the request before dispatch."""
        if path.startswith(API):
            host = request.headers.get("host")
            if not host_allowed(host, self.config):
                logger.warning("request refused: host %r not allowed path=%s", host, path)
                return problem(ErrorCode.E_VISIBILITY_DENIED, "Host is not allowed")
            if not request_origin_ok(request.method, request.headers.get("origin"), host, self.config):
                logger.warning("request refused: cross-site origin path=%s", path)
                return problem(ErrorCode.E_VISIBILITY_DENIED, "Cross-origin request denied")
        if (
            path.startswith(API)
            and not any(path.startswith(p) for p in _UNAUTH_PATHS)
            and not _is_public_invite_request(request.method, path)
        ):
            denied = await self._authenticate(request)
            if denied is not None:
                return denied
        if self._too_large(request, path):
            return problem(ErrorCode.E_PAYLOAD_TOO_LARGE, "Upload exceeds the size limit")
        self._limit_body(request, path)
        return None

    async def _authenticate(self, request: Request) -> Response | None:
        host = request.client.host if request.client else ""
        forwarded_for = request.headers.get("x-forwarded-for")
        proxied = bool(forwarded_for or request.headers.get("x-forwarded-host"))
        try:
            auth = await authenticate(
                self.c,
                authorization=request.headers.get("Authorization"),
                host=host,
                proxied=proxied,
                forwarded_for=forwarded_for,
            )
        except AuthRateLimited as exc:
            # HTTP 429 lets clients distinguish throttling from invalid credentials.
            response = problem(exc.code, exc.message, status=429, extra=exc.details)
            response.headers["Retry-After"] = str(exc.retry_after_s)
            return response
        except DomainError as exc:
            return problem(exc.code, exc.message)
        request.state.principal = auth.principal
        request.state.session = auth.session
        return None

    def _too_large(self, request: Request, path: str) -> bool:
        length = request.headers.get("content-length")
        if not (length and length.isdigit()):
            return False
        return int(length) > self._body_limit(path) + 64 * 1024

    def _body_limit(self, path: str) -> int:
        from fireside.models.limits import MODULE_PACKAGE_BYTES, RULE_PACKAGE_BYTES

        if path == f"{API}/modules/import":
            return MODULE_PACKAGE_BYTES
        if path == f"{API}/rules/import":
            return RULE_PACKAGE_BYTES
        if path.endswith("/media"):
            return self.config.media.max_upload_bytes
        return self.config.server.max_upload_mb * 1024 * 1024

    def _limit_body(self, request: Request, path: str) -> None:
        """Enforce the body limit even without a Content-Length header."""
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return
        limit = self._body_limit(path) + 64 * 1024
        received = 0
        original = request._receive

        async def receive() -> Message:
            nonlocal received
            message = await original()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    # FastAPI wraps body parsing errors as HTTP 400. Raise HTTPException to preserve the status.
                    raise HTTPException(status_code=413, detail="Upload exceeds the size limit")
            return message

        request._receive = receive

    def _decorate(self, request: Request, response: Response, path: str, tid: str) -> None:
        response.headers["X-Trace-Id"] = tid
        _never_cache_image_errors(path, response)
        if request.method == "GET" and _PREVIEW_PATH.match(path) is not None:
            response.headers["Cache-Control"] = "no-store"
        is_api = path.startswith(API)
        if self.config.server.expose_llm_calls_header and is_api:
            response.headers["X-LLM-Calls"] = str(llm_call_count.get())
        if is_api and request.method != "GET":
            logger.info("%s %s → %s", request.method, path, response.status_code)


def _install_routers(app: FastAPI) -> None:
    for r in (
        health.router,
        worlds.router,
        worlds.body_router,
        markdown.router,
        modules.router,
        rules.router,
        agents.router,
        authoring.router,
        games.router,
        settings.router,
        media.router,
        access.router,
        realtime.router,
    ):
        app.include_router(r, prefix=API)

    @app.api_route(API + "/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    async def api_not_found(rest: str) -> Response:
        return problem(ErrorCode.E_NOT_FOUND, f"Unknown endpoint: /{rest}")


def _never_cache_image_errors(path: str, response: Response) -> None:
    """Keep caches from remembering that an image address failed, since the image may exist later."""
    if path.startswith(_IMAGE_PATHS) and response.status_code >= 400:
        response.headers["Cache-Control"] = "no-store"


class _HashedAssets(StaticFiles):
    """Serve the built frontend assets, whose hashed names let browsers and proxies cache them forever."""

    @override
    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304):
            response.headers["Cache-Control"] = _HASHED_ASSET_CACHE_CONTROL
        return response


def _install_spa(app: FastAPI, static_dir: Path | None) -> None:
    """Serve the bundled frontend and its client-side routes."""
    if static_dir is not None and (static_dir / "assets").exists():
        app.mount("/assets", _HashedAssets(directory=static_dir / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str) -> Response:
        if static_dir is None:
            return PlainTextResponse("Fireside API is running. Start the frontend with cd frontend && pnpm dev.")
        target = static_dir / path
        if path and target.is_file() and static_dir in target.resolve().parents:
            return FileResponse(target)
        return FileResponse(static_dir / "index.html", headers={"Cache-Control": "no-cache"})


def openapi_document(app: FastAPI) -> dict[str, Any]:
    return app.openapi()
