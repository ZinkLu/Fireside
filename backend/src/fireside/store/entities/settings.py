"""Workspace preferences and installed samples."""

from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from fireside.store.orm.base import Base
from fireside.store.orm.types import JsonOf
from fireside_models.ids import ModuleId, ModuleVersionId
from fireside_models.samples import SampleInstall


class SettingEntity(Base):
    __tablename__ = "settings"
    __table_args__ = (CheckConstraint("json_valid(value_json)", name="value_json"),)

    key: Mapped[str] = mapped_column(primary_key=True)
    # Settings contain serialized configuration objects keyed by kind.
    # Configuration models live in their owning packages, so this column stores a JSON object.
    # Callers supply the model class to get_model and put_model for typed access.
    value: Mapped[dict[str, Any]] = mapped_column("value_json", JsonOf(dict[str, Any]))
    updated_at: Mapped[datetime]


class SampleInstallEntity(Base):
    __tablename__ = "sample_installs"

    name: Mapped[str] = mapped_column(primary_key=True)
    module_id: Mapped[ModuleId] = mapped_column(ForeignKey("modules.id", ondelete="CASCADE"))
    module_version_id: Mapped[ModuleVersionId]
    version: Mapped[str]
    installed_at: Mapped[datetime]

    def to_domain(self) -> SampleInstall:
        return SampleInstall(
            name=self.name,
            version=self.version,
            module_id=self.module_id,
            module_version_id=self.module_version_id,
            installed_at=self.installed_at,
        )


__all__ = [
    "SampleInstallEntity",
    "SettingEntity",
]
