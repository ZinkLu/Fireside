"""Query the exact rule snapshot pinned when the game was opened."""

from __future__ import annotations

from fireside_ioc import BaseService
from fireside_kernel.errors import NotFound, ValidationError

from fireside.store.repos.games import SqlGameRepository
from fireside.store.repos.modules import SqlModuleVersionRepository
from fireside.store.repos.rules import SqlRuleRepository
from fireside.store.repos.world import SqlWorldRepository
from fireside_models.ids import EntityId, GameId
from fireside_models.module import ModuleContent
from fireside_models.rule import RuleSnapshot
from fireside_models.world import Entity, LibraryEntry


class RuleToolService(BaseService):
    games: SqlGameRepository
    module_versions: SqlModuleVersionRepository
    worlds: SqlWorldRepository
    rule_snapshots: SqlRuleRepository

    async def snapshot(self, game_id: GameId) -> RuleSnapshot:
        game = await self.games.get(game_id)
        if game is None:
            raise NotFound("game", game_id)
        snapshot = await self.rule_snapshots.get(game.rule_snapshot_id) if game.rule_snapshot_id else None
        if snapshot is None:
            raise ValidationError("No rule snapshot is bound to this game.")
        return snapshot

    async def search(self, game_id: GameId, query: str) -> str:
        snapshot = await self.snapshot(game_id)
        return "\n".join(await self.rule_snapshots.search(snapshot.id, query)) or "No matching rule documents."

    async def read(self, game_id: GameId, path: str) -> str:
        snapshot = await self.snapshot(game_id)
        doc = snapshot.document(path)
        if doc is None:
            raise NotFound("rule document", path)
        return doc.body_markdown

    async def _content(self, game_id: GameId) -> ModuleContent:
        game = await self.games.get(game_id)
        if game is None:
            raise NotFound("game", game_id)
        version = await self.module_versions.get(game.module_version_id)
        if version is None:
            raise NotFound("module version", game.module_version_id)
        return version.content

    async def search_world(self, game_id: GameId, query: str) -> list[LibraryEntry]:
        content = await self._content(game_id)
        labels = {source.snapshot_id: source.name for source in content.sources}
        refs = {(e.source.snapshot_id, e.source.document_id): e for e in content.entities if e.source}
        terms = query.casefold().split()
        results = [
            LibraryEntry(
                snapshot_id=sid,
                document_id=eid,
                name=e.name,
                aliases=e.aliases,
                doc_type=e.doc_type,
                world_name=labels[sid],
            )
            for (sid, eid), e in refs.items()
            if all(
                t in f"{e.name} {e.doc_type} {e.aliases} {e.summary} {e.body_markdown} {e.attributes}".casefold()
                for t in terms
            )
        ]
        matches = await self.worlds.search_sources(tuple(labels), query, 40 + len(refs))
        results.extend(r for r in matches if (r.snapshot_id, r.document_id) not in refs)
        results.sort(
            key=lambda r: (
                r.name.casefold() != query.casefold() and query.casefold() not in {a.casefold() for a in r.aliases}
            )
        )
        return results[:40]

    async def read_world(self, game_id: GameId, snapshot_id: str, document_id: EntityId) -> Entity:
        content = await self._content(game_id)
        if snapshot_id in {s.snapshot_id for s in content.sources}:
            for entity in content.entities:
                if entity.source and (entity.source.snapshot_id, entity.source.document_id) == (
                    snapshot_id,
                    document_id,
                ):
                    return entity
            doc = await self.worlds.source_document(snapshot_id, document_id)
            if doc:
                return doc
        raise NotFound("world document", document_id)
