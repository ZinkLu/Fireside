"""Persist authoring history and conditionally update proposals."""

import logging

from fireside_authoring.domain.model import AuthoringMessage, AuthoringSession, Proposal, ProposalStatus
from fireside_kernel.ids import AuthoringProposalId, AuthoringSessionId, ModuleId, WorldId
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

    async def by_module(self, module_id: ModuleId) -> tuple[AuthoringSession, ...]:
        rows = await self._execute(
            select(AuthoringSessionEntity)
            .where(AuthoringSessionEntity.module_id == module_id)
            .order_by(AuthoringSessionEntity.updated_at.desc(), AuthoringSessionEntity.id.desc())
            .execution_options(populate_existing=True)
        )
        return tuple(row.to_domain() for row in rows.scalars())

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

    async def read_history(
        self, world_id: WorldId, module_id: ModuleId | None, session_id: AuthoringSessionId | None
    ) -> tuple[tuple[Proposal, ...], frozenset[AuthoringProposalId]]:
        t = AuthoringProposalEntity
        scope = select(t.id, t.status).where(t.world_id == world_id, t.module_id == module_id)
        if session_id is not None:
            scope = scope.where(t.session_id == session_id)
        index = (await self._execute(scope.order_by(t.id))).all()
        # A terminal proposal is immutable. Only recent summaries and proposals that can still change
        # need their operations materialized at submission. Older terminal diffs can be loaded on demand.
        recent = {key for key, _ in index[-5:]}
        captured_ids = [key for key, status in index if key in recent or status == "pending"]
        archived = frozenset(key for key, status in index if key not in recent and status != "pending")
        captured: list[Proposal] = []
        for start in range(0, len(captured_ids), 500):
            rows = await self._execute(
                select(t)
                .where(t.id.in_(captured_ids[start : start + 500]))
                .order_by(t.id)
                .execution_options(populate_existing=True)
            )
            captured.extend(row.to_domain() for row in rows.scalars())
        return tuple(captured), archived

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
