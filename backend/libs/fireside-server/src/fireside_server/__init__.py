"""fireside-server：FastAPI、DTO、实时连接（WebSocket）、任务执行器、组合用例、静态托管、设置（design/10-backend/15-server.md）。"""

from fireside_server.app import create_app, openapi_document
from fireside_server.config import FiresideConfig, load_settings
from fireside_server.container import Container

__all__ = ["Container", "FiresideConfig", "create_app", "load_settings", "openapi_document"]
