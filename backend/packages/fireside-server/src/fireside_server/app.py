"""API 入口。启动时组装容器并植入示例世界（首次运行体验，PRD §13.2 P0）。"""

from fastapi import FastAPI

from fireside_server.container import Container
from fireside_server.routes import build_router
from fireside_server.seed import seed_if_empty


def create_app() -> FastAPI:
    app = FastAPI(title="Fireside API")
    container = Container()
    seed_if_empty(container)
    app.include_router(build_router(container))

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
