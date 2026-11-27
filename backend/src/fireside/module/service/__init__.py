"""Module and module package services. Importing this package registers them with the container."""

from fireside.module.service.modules import ModuleService
from fireside.module.service.packages import ModulePackageService

__all__ = ["ModulePackageService", "ModuleService"]
