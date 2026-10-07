"""设置与示例安装记录的表：settings / sample_installs。"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fireside_kernel.ids import ActId, BranchId, ChannelId, WorldId
from sqlalchemy import CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column

from fireside_store.orm.base import Base
from fireside_store.orm.types import JsonOf


class SettingEntity(Base):
    __tablename__ = "settings"
    __table_args__ = (CheckConstraint("json_valid(value_json)", name="value_json"),)

    key: Mapped[str] = mapped_column(primary_key=True)
    # 按 key 区分形状的键值表（routing / media_routing / preferences …，各是一个配置 Pydantic 模型的 model_dump）。
    # 表本身不认识这些模型（它们属于 server / llm / mediagen 的配置段），所以列上保持 JSON 对象；
    # 有类型的读写走仓储的 ``get_model`` / ``put_model``（调用方给出模型类）。
    value: Mapped[dict[str, Any]] = mapped_column("value_json", JsonOf(dict[str, Any]))
    updated_at: Mapped[datetime]


@dataclass(frozen=True, kw_only=True)
class SampleInstall:
    """一次示例安装（``sample_installs`` 行）。示例包只依赖 kernel，所以这个值对象放在 store。"""

    name: str
    version: str
    world_id: WorldId
    channel_id: ChannelId | None = None
    branch_id: BranchId | None = None
    act_id: ActId | None = None
    installed_at: datetime


class SampleInstallEntity(Base):
    __tablename__ = "sample_installs"

    name: Mapped[str] = mapped_column(primary_key=True)
    world_id: Mapped[WorldId] = mapped_column(primary_key=True)
    version: Mapped[str]
    installed_at: Mapped[datetime]
    channel_id: Mapped[ChannelId | None] = mapped_column(default=None)
    branch_id: Mapped[BranchId | None] = mapped_column(default=None)
    act_id: Mapped[ActId | None] = mapped_column(default=None)

    def to_domain(self) -> SampleInstall:
        return SampleInstall(
            name=self.name,
            version=self.version,
            world_id=self.world_id,
            channel_id=self.channel_id,
            branch_id=self.branch_id,
            act_id=self.act_id,
            installed_at=self.installed_at,
        )


__all__ = ["SampleInstall", "SampleInstallEntity", "SettingEntity"]
