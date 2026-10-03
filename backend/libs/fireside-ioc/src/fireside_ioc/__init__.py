"""Fireside 的 IoC 机制：容器与 BaseService（照 puzle-script-ioc）。"""

from fireside_ioc.application import ApplicationContainer
from fireside_ioc.base_service import BaseService

__all__ = ["ApplicationContainer", "BaseService"]
