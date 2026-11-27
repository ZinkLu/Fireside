"""Bundled sample installation records."""

from dataclasses import dataclass
from datetime import datetime

from fireside_models.ids import ModuleId, ModuleVersionId


@dataclass(frozen=True, kw_only=True)
class SampleInstall:
    """Persistent identifiers for a bundled sample installation."""

    name: str
    version: str
    module_id: ModuleId
    module_version_id: ModuleVersionId
    installed_at: datetime
