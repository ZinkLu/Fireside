"""Installed sample records."""

from datetime import datetime

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from fireside.models.ids import ModuleId, ModuleVersionId
from fireside.models.samples import SampleInstall
from fireside.store.orm.base import Base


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


__all__ = ["SampleInstallEntity"]
