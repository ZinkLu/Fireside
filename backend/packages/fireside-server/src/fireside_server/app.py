"""API 入口。启动时组装容器并植入示例世界（首次运行体验，PRD §13.2 P0）。

存储：FIRESIDE_DB 指定 SQLite 文件路径（默认 .data/fireside.db）；设为 ":memory:" 则进程内存、重启即失。
用工厂启动：uvicorn fireside_server.app:create_app --factory
"""

import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fireside_store import MemoryStore, SqliteStore, Store

from fireside_server.container import Container
from fireside_server.routes import build_router
from fireside_server.seed import seed_if_empty

DB_ENV = "FIRESIDE_DB"
DEFAULT_DB = ".data/fireside.db"


def default_store() -> Store:
    path = os.environ.get(DB_ENV, DEFAULT_DB)
    return MemoryStore() if path == ":memory:" else SqliteStore(path)


def create_app(store: Store | None = None) -> FastAPI:
    app = FastAPI(title="Fireside API")
    container = Container(store or default_store())
    seed_if_empty(container)
    app.state.container = container
    app.include_router(build_router(container))

    @app.exception_handler(KeyError)
    async def not_found(_: Request, exc: KeyError) -> JSONResponse:
        return JSONResponse({"detail": "要找的东西不存在"}, status_code=404)

    @app.exception_handler(ValueError)
    async def conflict(_: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app
