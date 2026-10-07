"""完整主题快照与安装级共享模板。"""

import logging
from datetime import datetime
from typing import Self

from fireside_kernel.ids import ChannelId, ThemeTemplateId
from fireside_theme.domain.model import StoryTheme, ThemeSource, ThemeSpec, ThemeTemplate
from sqlalchemy import CheckConstraint, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from fireside_store.orm.base import Base
from fireside_store.orm.types import JsonOf

logger = logging.getLogger(__name__)


class ThemeTemplateEntity(Base):
    __tablename__ = "theme_templates"
    __table_args__ = (CheckConstraint("json_valid(spec_json)", name="spec_json"),)

    id: Mapped[ThemeTemplateId] = mapped_column(primary_key=True)
    name: Mapped[str]
    description: Mapped[str]
    spec: Mapped[ThemeSpec] = mapped_column("spec_json", JsonOf(ThemeSpec))
    builtin: Mapped[bool]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]

    def to_domain(self) -> ThemeTemplate:
        return ThemeTemplate(
            id=self.id,
            name=self.name,
            description=self.description,
            spec=self.spec,
            builtin=self.builtin,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )

    @classmethod
    def from_domain(cls, value: ThemeTemplate) -> Self:
        return cls(
            id=value.id,
            name=value.name,
            description=value.description,
            spec=value.spec,
            builtin=value.builtin,
            created_at=value.created_at,
            updated_at=value.updated_at,
        )


class StoryThemeEntity(Base):
    __tablename__ = "story_themes"
    __table_args__ = (
        CheckConstraint("json_valid(spec_json)", name="spec_json"),
        CheckConstraint("source IN ('generated','template','custom')", name="source"),
        CheckConstraint("revision >= 1", name="revision"),
    )

    channel_id: Mapped[ChannelId] = mapped_column(ForeignKey("channels.id", ondelete="CASCADE"), primary_key=True)
    template_id: Mapped[ThemeTemplateId | None] = mapped_column(ForeignKey("theme_templates.id", ondelete="SET NULL"))
    name: Mapped[str]
    spec: Mapped[ThemeSpec] = mapped_column("spec_json", JsonOf(ThemeSpec))
    source: Mapped[ThemeSource] = mapped_column(Text)
    revision: Mapped[int]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]

    def to_domain(self) -> StoryTheme:
        return StoryTheme(
            channel_id=self.channel_id,
            template_id=self.template_id,
            name=self.name,
            spec=self.spec,
            source=self.source,
            revision=self.revision,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )

    @classmethod
    def from_domain(cls, value: StoryTheme) -> Self:
        return cls(
            channel_id=value.channel_id,
            template_id=value.template_id,
            name=value.name,
            spec=value.spec,
            source=value.source,
            revision=value.revision,
            created_at=value.created_at,
            updated_at=value.updated_at,
        )
