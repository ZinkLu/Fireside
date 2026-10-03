"""主题 ORM 仓储；条件 UPDATE 保证客户端不会静默覆盖较新的编辑。"""

import logging

from fireside_theme.domain.model import StoryTheme, ThemeContext, ThemeTemplate
from sqlalchemy import select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from fireside_store.entities.channel import ChannelEntity, EventEntity, SeatEntity
from fireside_store.entities.theme import StoryThemeEntity, ThemeTemplateEntity
from fireside_store.entities.world import WorldEntity
from fireside_store.orm.repository import BaseEntityRepository, BaseRepository

logger = logging.getLogger(__name__)


class SqlThemeTemplateRepository(BaseEntityRepository[ThemeTemplateEntity]):
    async def get(self, template_id: str) -> ThemeTemplate | None:
        row = (
            await self._execute(select(ThemeTemplateEntity).where(ThemeTemplateEntity.id == template_id))
        ).scalar_one_or_none()
        return row.to_domain() if row else None

    async def list(self) -> list[ThemeTemplate]:
        rows = await self._execute(
            select(ThemeTemplateEntity).order_by(
                ThemeTemplateEntity.builtin.desc(), ThemeTemplateEntity.created_at, ThemeTemplateEntity.id
            )
        )
        return [row.to_domain() for row in rows.scalars()]

    async def add(self, template: ThemeTemplate) -> None:
        await self._add_entity(ThemeTemplateEntity.from_domain(template))

    async def add_if_absent(self, template: ThemeTemplate) -> None:
        values = self._columns(
            ThemeTemplateEntity,
            id=template.id,
            name=template.name,
            description=template.description,
            spec=template.spec,
            builtin=template.builtin,
            created_at=template.created_at,
            updated_at=template.updated_at,
        )
        await self._execute(
            sqlite_insert(ThemeTemplateEntity).values(values).on_conflict_do_nothing(index_elements=["id"])
        )


class SqlStoryThemeRepository(BaseEntityRepository[StoryThemeEntity]):
    async def get(self, channel_id: str) -> StoryTheme | None:
        row = (
            await self._execute(
                select(StoryThemeEntity)
                .where(StoryThemeEntity.channel_id == channel_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        return row.to_domain() if row else None

    async def add_if_absent(self, theme: StoryTheme) -> None:
        values = self._columns(
            StoryThemeEntity,
            channel_id=theme.channel_id,
            template_id=theme.template_id,
            name=theme.name,
            spec=theme.spec,
            source=theme.source,
            revision=theme.revision,
            created_at=theme.created_at,
            updated_at=theme.updated_at,
        )
        await self._execute(
            sqlite_insert(StoryThemeEntity).values(values).on_conflict_do_nothing(index_elements=["channel_id"])
        )

    async def replace(self, theme: StoryTheme, *, expected_revision: int) -> bool:
        rows = await self._execute(
            update(StoryThemeEntity)
            .where(StoryThemeEntity.channel_id == theme.channel_id, StoryThemeEntity.revision == expected_revision)
            .values(
                template_id=theme.template_id,
                name=theme.name,
                spec=theme.spec,
                source=theme.source,
                revision=theme.revision,
                updated_at=theme.updated_at,
            )
            .returning(StoryThemeEntity.channel_id)
        )
        return rows.scalar_one_or_none() is not None


class SqlThemeContextRepository(BaseRepository):
    async def get(self, channel_id: str) -> ThemeContext | None:
        row = (
            await self._execute(
                select(ChannelEntity.title, WorldEntity.description)
                .join(WorldEntity, WorldEntity.id == ChannelEntity.world_id)
                .where(ChannelEntity.id == channel_id)
            )
        ).one_or_none()
        if row is None:
            return None
        seats = set((await self._execute(select(SeatEntity.id).where(SeatEntity.channel_id == channel_id))).scalars())
        events = await self._execute(
            select(EventEntity.text, EventEntity.audience)
            .where(
                EventEntity.channel_id == channel_id,
                EventEntity.sub_channel_id.is_(None),
                EventEntity.kind.in_(("narration", "speech", "action", "degraded_summary")),
            )
            .order_by(EventEntity.created_at.desc(), EventEntity.seq.desc(), EventEntity.id.desc())
            .limit(128)
        )
        # 只使用所有现有席位均可见的公屏叙事；私聊、内心、导演备注与受限受众不进入配色推断。
        texts = [text[:1000] for text, audience in events if seats.issubset(audience)]
        return ThemeContext(
            channel_id=channel_id,
            title=row[0],
            world_description=row[1][:4000],
            public_story="\n".join(texts[:40])[:12000],
        )
