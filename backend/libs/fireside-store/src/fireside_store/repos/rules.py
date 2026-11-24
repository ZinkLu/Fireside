"""Mutable editing pointers and immutable, indexed rule snapshots."""

from __future__ import annotations

import re
from collections.abc import Sequence

from fireside_kernel.ids import RuleSnapshotId, WorldId
from fireside_world.domain.doc_schemas import RuleDocumentSchema, base_world_schema, resolve_rule_schema
from fireside_world.domain.module_markdown import stable_id
from fireside_world.domain.modules import document_paths
from fireside_world.domain.rules import Rule, RuleDocument, RuleSnapshot, rule_fingerprint
from sqlalchemy import insert, select, text, update
from sqlalchemy.dialects.sqlite import insert as upsert

from fireside_store.entities.rules import RuleEntity, RuleSnapshotEntity
from fireside_store.entities.world import EntityEntity, WorldEntity
from fireside_store.orm.repository import BaseRepository
from fireside_store.orm.session import get_clock


class SqlRuleRepository(BaseRepository):
    async def get(self, snapshot_id: RuleSnapshotId) -> RuleSnapshot | None:
        return (
            await self._execute(select(RuleSnapshotEntity.content).where(RuleSnapshotEntity.id == snapshot_id))
        ).scalar_one_or_none()

    async def rule(self, system: str) -> Rule | None:
        row = (
            await self._execute(
                select(RuleEntity).where(RuleEntity.system == system).execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        return row.to_domain() if row else None

    async def active(self, system: str) -> RuleSnapshot | None:
        return (
            await self._execute(
                select(RuleSnapshotEntity.content)
                .join(RuleEntity, RuleEntity.active_snapshot_id == RuleSnapshotEntity.id)
                .where(RuleEntity.system == system)
            )
        ).scalar_one_or_none()

    async def list_rules(self) -> Sequence[Rule]:
        rows = await self._execute(
            select(RuleEntity).order_by(RuleEntity.title).execution_options(populate_existing=True)
        )
        return tuple(row.to_domain() for row in rows.scalars())

    async def document_schema(self, system: str) -> RuleDocumentSchema:
        if not system:
            return base_world_schema()
        rule = await self.rule(system)
        if rule is None:
            from fireside_kernel.errors import NotFound

            raise NotFound("rule", system)
        return resolve_rule_schema(system, title=rule.title, extra_doc_types=rule.doc_types)

    async def save_rule(self, rule: Rule) -> None:
        values = self._columns(
            RuleEntity,
            system=rule.system,
            world_id=rule.world_id,
            title=rule.title,
            doc_types=rule.doc_types,
            active_snapshot_id=rule.active_snapshot_id,
        )
        stmt = upsert(RuleEntity).values(values)
        await self._execute(
            stmt.on_conflict_do_update(
                index_elements=["system"],
                set_={"title": stmt.excluded.title, "doc_types_json": stmt.excluded.doc_types_json},
            )
        )

    async def refresh(self, container_id: WorldId) -> None:
        row = (
            await self._execute(
                select(RuleEntity, WorldEntity.file_tree)
                .join(WorldEntity, WorldEntity.id == RuleEntity.world_id)
                .where(RuleEntity.world_id == container_id)
                .execution_options(populate_existing=True)
            )
        ).one_or_none()
        if not row:
            return
        rule = row[0].to_domain()
        tree = row[1]
        paths = document_paths(tree)
        docs = (
            await self._execute(
                select(EntityEntity)
                .where(EntityEntity.container_id == container_id)
                .order_by(EntityEntity.name)
                .execution_options(populate_existing=True)
            )
        ).scalars()
        documents = tuple(
            RuleDocument.of(doc.to_domain(), "/".join((*paths.get(doc.id, ()), doc.name))) for doc in docs
        )
        fingerprint = rule_fingerprint(rule.system, rule.title, rule.doc_types, tree, documents)
        snapshot_id = (
            await self._execute(select(RuleSnapshotEntity.id).where(RuleSnapshotEntity.fingerprint == fingerprint))
        ).scalar_one_or_none()
        if snapshot_id is None:
            snapshot_id = RuleSnapshotId(stable_id("rsn", fingerprint))
            snapshot = RuleSnapshot(
                id=snapshot_id,
                system=rule.system,
                title=rule.title,
                fingerprint=fingerprint,
                doc_types=rule.doc_types,
                file_tree=tree,
                documents=documents,
            )
            await self.archive(snapshot)
        await self._execute(
            update(RuleEntity).where(RuleEntity.system == rule.system).values(active_snapshot_id=snapshot_id)
        )

    async def archive(self, snapshot: RuleSnapshot) -> None:
        if await self.get(snapshot.id) is not None:
            return
        await self._execute(
            insert(RuleSnapshotEntity).values(
                id=snapshot.id,
                system=snapshot.system,
                title=snapshot.title,
                content=snapshot,
                fingerprint=snapshot.fingerprint,
                created_at=get_clock().now(),
            )
        )
        if snapshot.documents:
            await self._execute(
                text(
                    "INSERT INTO rule_document_fts(snapshot_id,path,name,body_markdown) VALUES (:sid,:path,:name,:body)"
                ),
                [
                    {"sid": snapshot.id, "path": doc.path, "name": doc.name, "body": doc.body_markdown}
                    for doc in snapshot.documents
                ],
            )

    async def search(self, snapshot_id: RuleSnapshotId, query: str) -> list[str]:
        words = re.findall(r"\w+", query)[:12]
        if not words:
            return []
        expression = " AND ".join('"' + word + '"' for word in words)
        result = await self._execute(
            text(
                "SELECT path FROM rule_document_fts WHERE snapshot_id=:sid "
                "AND rule_document_fts MATCH :q ORDER BY rank LIMIT 12"
            ),
            {"sid": snapshot_id, "q": expression},
        )
        return list(result.scalars())

    async def read(self, snapshot_id: RuleSnapshotId, path: str) -> RuleDocument | None:
        snapshot = await self.get(snapshot_id)
        return snapshot.document(path) if snapshot else None
