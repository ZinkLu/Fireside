"""短事务持久化创作会话；所有读取重新载入避免 ORM 身份缓存掩盖冲突。"""

import logging

from fireside_authoring.domain.model import AuthoringMessage, AuthoringSession, Proposal
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from fireside_store.entities.authoring import AuthoringMessageEntity, AuthoringProposalEntity, AuthoringSessionEntity
from fireside_store.orm.repository import BaseRepository

logger = logging.getLogger(__name__)


class SqlAuthoringRepository(BaseRepository):
    async def get_session(self, session_id: str) -> AuthoringSession | None:
        row = (
            await self._execute(
                select(AuthoringSessionEntity)
                .where(AuthoringSessionEntity.id == session_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        return row.to_domain() if row else None

    async def sessions_for_world(self, world_id: str) -> tuple[AuthoringSession, ...]:
        rows = await self._execute(
            select(AuthoringSessionEntity)
            .where(AuthoringSessionEntity.world_id == world_id)
            .order_by(AuthoringSessionEntity.updated_at.desc(), AuthoringSessionEntity.id.desc())
            .execution_options(populate_existing=True)
        )
        return tuple(row.to_domain() for row in rows.scalars())

    async def save_session(self, session: AuthoringSession) -> None:
        values = self._columns(
            AuthoringSessionEntity,
            id=session.id,
            world_id=session.world_id,
            updated_at=session.updated_at,
            data=session,
        )
        stmt = sqlite_insert(AuthoringSessionEntity).values(values)
        await self._execute(
            stmt.on_conflict_do_update(
                index_elements=["id"],
                set_={"updated_at": stmt.excluded.updated_at, "data_json": stmt.excluded.data_json},
            )
        )

    async def messages_for_session(self, session_id: str) -> tuple[AuthoringMessage, ...]:
        rows = await self._execute(
            select(AuthoringMessageEntity)
            .where(AuthoringMessageEntity.session_id == session_id)
            .order_by(AuthoringMessageEntity.id)
            .execution_options(populate_existing=True)
        )
        return tuple(row.to_domain() for row in rows.scalars())

    async def add_message(self, message: AuthoringMessage) -> None:
        await self._execute(
            sqlite_insert(AuthoringMessageEntity).values(
                self._columns(AuthoringMessageEntity, id=message.id, session_id=message.session_id, data=message)
            )
        )

    async def get_proposal(self, proposal_id: str) -> Proposal | None:
        row = (
            await self._execute(
                select(AuthoringProposalEntity)
                .where(AuthoringProposalEntity.id == proposal_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        return row.to_domain() if row else None

    async def proposals_for_session(self, session_id: str) -> tuple[Proposal, ...]:
        rows = await self._execute(
            select(AuthoringProposalEntity)
            .where(AuthoringProposalEntity.session_id == session_id)
            .order_by(AuthoringProposalEntity.id)
            .execution_options(populate_existing=True)
        )
        return tuple(row.to_domain() for row in rows.scalars())

    async def save_proposal(self, proposal: Proposal) -> None:
        values = self._columns(
            AuthoringProposalEntity,
            id=proposal.id,
            world_id=proposal.world_id,
            session_id=proposal.session_id,
            data=proposal,
        )
        stmt = sqlite_insert(AuthoringProposalEntity).values(values)
        await self._execute(
            stmt.on_conflict_do_update(index_elements=["id"], set_={"data_json": stmt.excluded.data_json})
        )

    async def proposals_for_world(self, world_id: str) -> tuple[Proposal, ...]:
        rows = await self._execute(
            select(AuthoringProposalEntity)
            .where(AuthoringProposalEntity.world_id == world_id)
            .order_by(AuthoringProposalEntity.id.desc())
            .limit(100)
            .execution_options(populate_existing=True)
        )
        return tuple(row.to_domain() for row in rows.scalars())
