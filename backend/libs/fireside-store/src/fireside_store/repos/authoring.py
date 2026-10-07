"""创作会话、消息与提案的 ORM 仓储，只返回领域对象。

提案的状态变更是条件 UPDATE（仍是 pending 且版本号没变才写），并发的另一份改动不会被静默覆盖。
读取带 ``populate_existing``：同一会话里先读后改再读时，拿到的是库里的最新值而不是身份映射里的旧对象。
"""

import logging

from fireside_authoring.domain.model import AuthoringMessage, AuthoringSession, Proposal, ProposalStatus
from fireside_kernel.ids import AuthoringProposalId, AuthoringSessionId, WorldId
from sqlalchemy import select, update

from fireside_store.entities.authoring import AuthoringMessageEntity, AuthoringProposalEntity, AuthoringSessionEntity
from fireside_store.orm.repository import BaseEntityRepository

logger = logging.getLogger(__name__)


class SqlAuthoringSessionRepository(BaseEntityRepository[AuthoringSessionEntity]):
    async def get(self, session_id: AuthoringSessionId) -> AuthoringSession | None:
        row = (
            await self._execute(
                select(AuthoringSessionEntity)
                .where(AuthoringSessionEntity.id == session_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        return row.to_domain() if row else None

    async def by_world(self, world_id: WorldId) -> tuple[AuthoringSession, ...]:
        rows = await self._execute(
            select(AuthoringSessionEntity)
            .where(AuthoringSessionEntity.world_id == world_id)
            .order_by(AuthoringSessionEntity.updated_at.desc(), AuthoringSessionEntity.id.desc())
            .execution_options(populate_existing=True)
        )
        return tuple(row.to_domain() for row in rows.scalars())

    async def add(self, session: AuthoringSession) -> None:
        await self._add_entity(AuthoringSessionEntity.from_domain(session))

    async def save(self, session: AuthoringSession) -> None:
        await self._execute(
            update(AuthoringSessionEntity)
            .where(AuthoringSessionEntity.id == session.id)
            .values(title=session.title, updated_at=session.updated_at)
        )


class SqlAuthoringMessageRepository(BaseEntityRepository[AuthoringMessageEntity]):
    async def by_session(self, session_id: AuthoringSessionId) -> tuple[AuthoringMessage, ...]:
        rows = await self._execute(
            select(AuthoringMessageEntity)
            .where(AuthoringMessageEntity.session_id == session_id)
            .order_by(AuthoringMessageEntity.id)
            .execution_options(populate_existing=True)
        )
        return tuple(row.to_domain() for row in rows.scalars())

    async def add(self, message: AuthoringMessage) -> None:
        await self._add_entity(AuthoringMessageEntity.from_domain(message))


class SqlAuthoringProposalRepository(BaseEntityRepository[AuthoringProposalEntity]):
    async def get(self, proposal_id: AuthoringProposalId) -> Proposal | None:
        row = (
            await self._execute(
                select(AuthoringProposalEntity)
                .where(AuthoringProposalEntity.id == proposal_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        return row.to_domain() if row else None

    async def by_session(self, session_id: AuthoringSessionId) -> tuple[Proposal, ...]:
        rows = await self._execute(
            select(AuthoringProposalEntity)
            .where(AuthoringProposalEntity.session_id == session_id)
            .order_by(AuthoringProposalEntity.id)
            .execution_options(populate_existing=True)
        )
        return tuple(row.to_domain() for row in rows.scalars())

    async def by_world(
        self, world_id: WorldId, *, status: ProposalStatus | None = None, limit: int = 100
    ) -> tuple[Proposal, ...]:
        stmt = select(AuthoringProposalEntity).where(AuthoringProposalEntity.world_id == world_id)
        if status is not None:
            stmt = stmt.where(AuthoringProposalEntity.status == status)
        rows = await self._execute(
            stmt.order_by(AuthoringProposalEntity.id.desc()).limit(limit).execution_options(populate_existing=True)
        )
        return tuple(row.to_domain() for row in rows.scalars())

    async def add(self, proposal: Proposal) -> None:
        await self._add_entity(AuthoringProposalEntity.from_domain(proposal))

    async def update_pending(self, proposal: Proposal, *, expected_revision: int) -> bool:
        rows = await self._execute(
            update(AuthoringProposalEntity)
            .where(
                AuthoringProposalEntity.id == proposal.id,
                AuthoringProposalEntity.status == "pending",
                AuthoringProposalEntity.revision == expected_revision,
            )
            .values(
                status=proposal.status,
                operations=proposal.operations,
                revision=proposal.revision,
                applied_operation_indexes=proposal.applied_operation_indexes,
                result_ids=proposal.result_ids,
                resolved_at=proposal.resolved_at,
            )
            .returning(AuthoringProposalEntity.id)
        )
        updated = rows.scalar_one_or_none() is not None
        if not updated:
            logger.info(
                "authoring proposal not updated (stale) proposal=%s expected=%d", proposal.id, expected_revision
            )
        return updated
