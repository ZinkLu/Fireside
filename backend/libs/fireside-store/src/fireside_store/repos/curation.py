"""curation 仓储（ORM）：fact_candidates / conflicts / annotations（索引列 + ``data_json`` = 领域对象本身）。"""

from __future__ import annotations

import logging
from collections.abc import Sequence

from fireside_curation.domain.annotation import Annotation, AnnotationStatus
from fireside_curation.domain.candidate import CandidateStatus, FactCandidate
from fireside_curation.domain.conflict import Conflict, ConflictStatus
from fireside_kernel.ids import ActId, AnnotationId, CandidateId, ChannelId, ConflictId
from sqlalchemy import Select, delete, select, update

from fireside_store.entities.curation import AnnotationEntity, ConflictEntity, FactCandidateEntity
from fireside_store.orm.repository import BaseEntityRepository

logger = logging.getLogger(__name__)


def _rowcount(result: object) -> int:
    return int(getattr(result, "rowcount", 0) or 0)


class SqlCandidateRepository(BaseEntityRepository[FactCandidateEntity]):
    async def _list(self, stmt: Select[FactCandidateEntity]) -> list[FactCandidate]:
        stmt = stmt.order_by(FactCandidateEntity.created_at, FactCandidateEntity.id)
        return [e.to_domain() for e in (await self._execute(stmt)).scalars()]

    async def add_many(self, items: Sequence[FactCandidate]) -> None:
        for c in items:
            await self._add_entity(FactCandidateEntity.from_domain(c))
        logger.debug("candidates added n=%d", len(items))

    async def get(self, candidate_id: CandidateId) -> FactCandidate | None:
        e = await self._get_entity(candidate_id)
        return e.to_domain() if e else None

    async def save(self, item: FactCandidate) -> None:
        await self._execute(
            update(FactCandidateEntity)
            .where(FactCandidateEntity.id == item.id)
            .values(
                act_id=item.act_id,
                channel_id=item.channel_id,
                status=item.status,
                materialize_in_act_id=item.materialize_in_act_id,
                materialized_fact_id=item.materialized_fact_id,
                data=item,
                created_at=item.created_at,
                decided_at=item.decided_at,
            )
        )
        logger.debug("candidate saved id=%s status=%s", item.id, item.status)

    async def list_for_act(self, act_id: ActId) -> list[FactCandidate]:
        return await self._list(select(FactCandidateEntity).where(FactCandidateEntity.act_id == act_id))

    async def list_for_channel(
        self, channel_id: ChannelId, *, status: CandidateStatus | None = None
    ) -> list[FactCandidate]:
        stmt = select(FactCandidateEntity).where(FactCandidateEntity.channel_id == channel_id)
        if status:
            stmt = stmt.where(FactCandidateEntity.status == status)
        return await self._list(stmt)

    async def list_to_materialize(self, act_id: ActId) -> list[FactCandidate]:
        return await self._list(
            select(FactCandidateEntity).where(
                FactCandidateEntity.status == "adopted",
                FactCandidateEntity.materialize_in_act_id == act_id,
                FactCandidateEntity.materialized_fact_id.is_(None),
            )
        )

    async def list_by_materialize_target(self, act_id: ActId) -> list[FactCandidate]:
        """他幕候选的迟采纳决策指向 ``act_id``（不含本幕自己的候选）。"""
        return await self._list(
            select(FactCandidateEntity).where(
                FactCandidateEntity.materialize_in_act_id == act_id, FactCandidateEntity.act_id != act_id
            )
        )

    async def delete_for_act(self, act_id: ActId) -> int:
        n = _rowcount(await self._execute(delete(FactCandidateEntity).where(FactCandidateEntity.act_id == act_id)))
        logger.debug("candidates deleted act=%s n=%d", act_id, n)
        return n


class SqlConflictRepository(BaseEntityRepository[ConflictEntity]):
    async def _list(self, stmt: Select[ConflictEntity]) -> list[Conflict]:
        stmt = stmt.order_by(ConflictEntity.created_at, ConflictEntity.id)
        return [e.to_domain() for e in (await self._execute(stmt)).scalars()]

    async def add_many(self, items: Sequence[Conflict]) -> None:
        for k in items:
            await self._add_entity(ConflictEntity.from_domain(k))
        logger.debug("conflicts added n=%d", len(items))

    async def get(self, conflict_id: ConflictId) -> Conflict | None:
        e = await self._get_entity(conflict_id)
        return e.to_domain() if e else None

    async def save(self, item: Conflict) -> None:
        await self._execute(
            update(ConflictEntity)
            .where(ConflictEntity.id == item.id)
            .values(
                channel_id=item.channel_id,
                act_id=item.act_id,
                candidate_id=item.candidate_id,
                existing_fact_id=item.existing_fact_id,
                kind=item.kind,
                status=item.status,
                materialize_in_act_id=item.materialize_in_act_id,
                materialized_termination_id=item.materialized_termination_id,
                data=item,
                created_at=item.created_at,
                resolved_at=item.resolution.resolved_at if item.resolution else None,
            )
        )
        logger.debug("conflict saved id=%s status=%s", item.id, item.status)

    async def list_open(self, channel_id: ChannelId) -> list[Conflict]:
        return await self.list_for_channel(channel_id, status="open")

    async def list_for_channel(self, channel_id: ChannelId, *, status: ConflictStatus | None = None) -> list[Conflict]:
        stmt = select(ConflictEntity).where(ConflictEntity.channel_id == channel_id)
        if status:
            stmt = stmt.where(ConflictEntity.status == status)
        return await self._list(stmt)

    async def list_for_candidate(self, candidate_id: CandidateId) -> list[Conflict]:
        return await self._list(select(ConflictEntity).where(ConflictEntity.candidate_id == candidate_id))

    async def list_for_act(self, act_id: ActId) -> list[Conflict]:
        return await self._list(select(ConflictEntity).where(ConflictEntity.act_id == act_id))

    async def list_to_materialize(self, act_id: ActId) -> list[Conflict]:
        """已裁决为 take_new、目标是 ``act_id``、还没写终止记录的冲突。"""
        rows = await self._list(
            select(ConflictEntity).where(
                ConflictEntity.status == "resolved",
                ConflictEntity.materialize_in_act_id == act_id,
                ConflictEntity.materialized_termination_id.is_(None),
            )
        )
        return [k for k in rows if k.resolution is not None and k.resolution.choice == "take_new"]

    async def list_by_materialize_target(self, act_id: ActId) -> list[Conflict]:
        return await self._list(
            select(ConflictEntity).where(
                ConflictEntity.materialize_in_act_id == act_id, ConflictEntity.act_id != act_id
            )
        )

    async def open_for_lineage(self, channel_id: ChannelId, act_ids: Sequence[ActId]) -> list[ConflictId]:
        if not act_ids:
            return []
        rows = await self._execute(
            select(ConflictEntity.id)
            .where(
                ConflictEntity.channel_id == channel_id,
                ConflictEntity.status == "open",
                ConflictEntity.act_id.in_(list(act_ids)),
            )
            .order_by(ConflictEntity.created_at, ConflictEntity.id)
        )
        return list(rows.scalars())

    async def delete_for_act(self, act_id: ActId) -> int:
        n = _rowcount(await self._execute(delete(ConflictEntity).where(ConflictEntity.act_id == act_id)))
        logger.debug("conflicts deleted act=%s n=%d", act_id, n)
        return n


class SqlAnnotationRepository(BaseEntityRepository[AnnotationEntity]):
    async def _list(self, stmt: Select[AnnotationEntity]) -> list[Annotation]:
        stmt = stmt.order_by(AnnotationEntity.created_at, AnnotationEntity.id)
        return [e.to_domain() for e in (await self._execute(stmt)).scalars()]

    async def add(self, item: Annotation) -> None:
        await self._add_entity(AnnotationEntity.from_domain(item))
        logger.debug("annotation added id=%s act=%s", item.id, item.act_id)

    async def get(self, annotation_id: AnnotationId) -> Annotation | None:
        e = await self._get_entity(annotation_id)
        return e.to_domain() if e else None

    async def save(self, item: Annotation) -> None:
        await self._execute(
            update(AnnotationEntity)
            .where(AnnotationEntity.id == item.id)
            .values(
                channel_id=item.channel_id,
                act_id=item.act_id,
                kind=item.kind,
                status=item.status,
                data=item,
                created_at=item.created_at,
                updated_at=item.updated_at,
            )
        )

    async def list_for_channel(self, channel_id: ChannelId, status: AnnotationStatus | None = None) -> list[Annotation]:
        stmt = select(AnnotationEntity).where(AnnotationEntity.channel_id == channel_id)
        if status:
            stmt = stmt.where(AnnotationEntity.status == status)
        return await self._list(stmt)

    async def open_threads(self, channel_id: ChannelId) -> list[Annotation]:
        return await self._list(
            select(AnnotationEntity).where(
                AnnotationEntity.channel_id == channel_id,
                AnnotationEntity.kind == "thread",
                AnnotationEntity.status == "open",
            )
        )

    async def for_acts(self, channel_id: ChannelId, act_ids: Sequence[ActId]) -> list[Annotation]:
        if not act_ids:
            return []
        return await self._list(
            select(AnnotationEntity).where(
                AnnotationEntity.channel_id == channel_id, AnnotationEntity.act_id.in_(list(act_ids))
            )
        )

    async def delete_for_act(self, act_id: ActId) -> int:
        n = _rowcount(await self._execute(delete(AnnotationEntity).where(AnnotationEntity.act_id == act_id)))
        logger.debug("annotations deleted act=%s n=%d", act_id, n)
        return n


__all__ = ["SqlAnnotationRepository", "SqlCandidateRepository", "SqlConflictRepository"]
