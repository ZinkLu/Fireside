"""派生物缓存的表：distill_cache / monologue_cache / derived_cache（可清空，INV-7）。"""

from datetime import datetime
from typing import Self

from fireside_kernel.ids import ActId
from sqlalchemy import Index
from sqlalchemy.orm import Mapped, mapped_column

from fireside_store.orm.base import Base
from fireside_store.orm.types import JsonOf


class DistillCacheEntity(Base):
    __tablename__ = "distill_cache"
    __table_args__ = (Index("idx_distill_cache_act", "act_id"),)

    cache_key: Mapped[str] = mapped_column(primary_key=True)
    text: Mapped[str]
    created_at: Mapped[datetime]
    act_id: Mapped[ActId | None] = mapped_column(default=None)

    def to_domain(self) -> str:
        """缓存值就是文本。"""
        return self.text

    @classmethod
    def from_domain(cls, key: str, value: str, *, act_id: ActId | None, created_at: datetime) -> Self:
        return cls(cache_key=key, text=value, created_at=created_at, act_id=act_id)


class MonologueCacheEntity(Base):
    __tablename__ = "monologue_cache"

    cache_key: Mapped[str] = mapped_column(primary_key=True)
    text: Mapped[str]
    created_at: Mapped[datetime]
    act_id: Mapped[ActId | None] = mapped_column(default=None)

    def to_domain(self) -> str:
        """缓存值就是文本。"""
        return self.text

    @classmethod
    def from_domain(cls, key: str, value: str, *, act_id: ActId | None, created_at: datetime) -> Self:
        return cls(cache_key=key, text=value, created_at=created_at, act_id=act_id)


class DerivedCacheEntity(Base):
    __tablename__ = "derived_cache"
    __table_args__ = (Index("idx_derived_cache_kind", "kind", "tip_act_id"),)

    cache_key: Mapped[str] = mapped_column(primary_key=True)
    kind: Mapped[str]
    # 值统一是字符串，以 JSON 字符串字面量存放（列要求合法 JSON）
    payload: Mapped[str] = mapped_column("payload_json", JsonOf(str))
    created_at: Mapped[datetime]
    tip_act_id: Mapped[ActId | None] = mapped_column(default=None)

    def to_domain(self) -> str:
        return self.payload

    @classmethod
    def from_domain(cls, key: str, value: str, *, kind: str, act_id: ActId | None, created_at: datetime) -> Self:
        return cls(cache_key=key, kind=kind, payload=value, created_at=created_at, tip_act_id=act_id)


__all__ = ["DerivedCacheEntity", "DistillCacheEntity", "MonologueCacheEntity"]
