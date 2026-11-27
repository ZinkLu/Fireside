"""Bundled sample installation records."""

from datetime import datetime

from fireside_models.base import FrozenModel
from fireside_models.ids import ModuleId, ModuleVersionId


class SampleInstall(FrozenModel):
    """Persistent identifiers for a bundled sample installation."""

    name: str
    version: str
    module_id: ModuleId
    module_version_id: ModuleVersionId
    installed_at: datetime
