"""Read and search the frozen material a game binds: its rule snapshot, its world sources and, for the table's
tools, its module version, worlds and rules as one library."""

from __future__ import annotations

from fireside_ioc import BaseService
from fireside_kernel.errors import NotFound, ValidationError

from fireside.models.document_index import SnapshotRef
from fireside.models.ids import EntityId, GameId
from fireside.models.module import ModuleContent
from fireside.models.play import Game
from fireside.models.rule import RuleSnapshot
from fireside.models.world import Entity, LibraryEntry
from fireside.play.document_index import DocumentIndex
from fireside.play.overlay import (
    DocType,
    Found,
    Library,
    Search,
    checked_doc_type,
    doc_types,
    excerpt,
    library,
    module_docs,
    shadowed,
    snapshots,
)
from fireside.store.repos.games import GameRepository
from fireside.store.repos.modules import ModuleVersionRepository
from fireside.store.repos.rules import RuleRepository
from fireside.store.repos.world import WorldRepository

#: How many documents a table search returns; each carries an excerpt to choose by.
_SEARCH_LIMIT = 15
_RULE_LIMIT = 12
_LIBRARY_LIMIT = 40


class RuleToolService(BaseService):
    games: GameRepository
    module_versions: ModuleVersionRepository
    worlds: WorldRepository
    rule_snapshots: RuleRepository
    index: DocumentIndex

    async def snapshot(self, game_id: GameId) -> RuleSnapshot:
        game = await self.games.get(game_id)
        if game is None:
            raise NotFound("game", game_id)
        snapshot = await self.rule_snapshots.get(game.rule_snapshot_id) if game.rule_snapshot_id else None
        if snapshot is None:
            raise ValidationError("No rule snapshot is bound to this game.")
        return snapshot

    async def search(self, game_id: GameId, query: str) -> str:
        """The paths of the bound rule documents a query finds, best first."""
        snapshot = await self.snapshot(game_id)
        found = await self.index.search([SnapshotRef(kind="rule", id=snapshot.id)], query, limit=_RULE_LIMIT)
        return "\n".join(hit.ref for hit in found.hits) or "No matching rule documents."

    async def read(self, game_id: GameId, path: str) -> str:
        snapshot = await self.snapshot(game_id)
        doc = snapshot.document(path)
        if doc is None:
            raise NotFound("rule document", path)
        return doc.body_markdown

    async def _game(self, game_id: GameId) -> tuple[Game, ModuleContent]:
        game = await self.games.get(game_id)
        if game is None:
            raise NotFound("game", game_id)
        version = await self.module_versions.get(game.module_version_id)
        if version is None:
            raise NotFound("module version", game.module_version_id)
        return game, version.content

    async def search_world(self, game_id: GameId, query: str) -> list[LibraryEntry]:
        """The world library of a game: the documents of its bound worlds, those its module version refers to or
        rewrites first and as the module has them. A query finds documents through the index, best first."""
        game, content = await self._game(game_id)
        labels = {source.snapshot_id: source.name for source in content.sources}
        rewrites = {
            (e.source.snapshot_id, e.source.document_id): e
            for e in content.entities
            if e.source and e.source.snapshot_id in labels
        }

        def entry(snapshot_id: str, document_id: EntityId, doc: Entity) -> LibraryEntry:
            return LibraryEntry(
                snapshot_id=snapshot_id,
                document_id=document_id,
                name=doc.name,
                aliases=doc.aliases,
                doc_type=doc.doc_type,
                world_name=labels[snapshot_id],
            )

        if not query.strip():
            listed = await self.worlds.search_sources(tuple(labels), "", _LIBRARY_LIMIT + len(rewrites))
            entries = [entry(sid, did, doc) for (sid, did), doc in rewrites.items()]
            entries += [row for row in listed if (row.snapshot_id, row.document_id) not in rewrites]
            return entries[:_LIBRARY_LIMIT]
        by_id = {doc.id: (key, doc) for key, doc in rewrites.items()}
        bound = [SnapshotRef(kind="world", id=snapshot_id) for snapshot_id in labels]
        found = await self.index.search(
            [SnapshotRef(kind="module", id=game.module_version_id), *bound],
            query,
            exclude=set(rewrites),
            # Module documents that stand for no world document are found too, and dropped below.
            limit=_LIBRARY_LIMIT + len(content.entities),
        )
        entries = []
        for hit in found.hits:
            if hit.snapshot.kind == "module":
                if (rewrite := by_id.get(EntityId(hit.key))) is not None:
                    entries.append(entry(*rewrite[0], rewrite[1]))
            elif (doc := await self.worlds.source_document(hit.snapshot.id, EntityId(hit.key))) is not None:
                entries.append(entry(hit.snapshot.id, doc.id, doc))
        return entries[:_LIBRARY_LIMIT]

    async def read_world(self, game_id: GameId, snapshot_id: str, document_id: EntityId) -> Entity:
        _, content = await self._game(game_id)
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

    async def doc_types(self, content: ModuleContent, rule: RuleSnapshot | None) -> tuple[DocType, ...]:
        """The document types of a game's frozen material. They follow from immutable snapshots alone, so they
        are the same for the whole life of the game."""
        world_types = await self.worlds.source_doc_types([source.snapshot_id for source in content.sources])
        return doc_types(content, world_types, rule)

    async def _rule(self, game: Game) -> RuleSnapshot | None:
        return await self.rule_snapshots.get(game.rule_snapshot_id) if game.rule_snapshot_id else None

    async def doc_type_keys(self, game: Game, content: ModuleContent) -> tuple[str, ...]:
        """The keys of a game's document types in their fixed order, as the table's search_docs offers them for
        doc_type. They are the types `search_docs` checks a filter against, and they follow from immutable snapshots
        alone, so every tool catalogue of the game offers the same keys."""
        return tuple(item.key for item in await self.doc_types(content, await self._rule(game)))

    async def search_docs(self, game: Game, content: ModuleContent, query: str, doc_type: str | None = None) -> Search:
        """Search a game's module version, bound worlds and rule snapshot as one library, best match first.

        A world document that the module version refers to or rewrites is found once, as that module document.
        `doc_type` keeps one of the game's document types and is refused, with the valid ones, when it is none.
        Each result carries the reference that reads it back, which no other document of the game answers to.
        """
        rule = await self._rule(game)
        if doc_type is not None:
            doc_type = checked_doc_type(await self.doc_types(content, rule), doc_type)
        found = await self.index.search(
            snapshots(game.module_version_id, content, game.rule_snapshot_id),
            query,
            doc_type=doc_type,
            exclude=shadowed(content),
            limit=_SEARCH_LIMIT,
        )
        if all(hit.snapshot.kind == "module" for hit in found.hits):
            # The path of a module document reads it whatever the other layers hold, so they stay unread.
            docs = Library(module_docs(game.module_version_id, content))
        else:
            world = await self.worlds.search_sources([source.snapshot_id for source in content.sources], "")
            docs = library(game.module_version_id, content, world, rule)
        results: list[Found] = []
        for hit in found.hits:
            # The index only ranks: a row whose document the game's snapshots do not hold is never shown.
            chosen = docs.get(hit.snapshot, hit.key)
            if chosen is None:
                continue
            doc = chosen.entity or await self.worlds.source_document(chosen.snapshot_id, EntityId(chosen.doc_id))
            if doc is not None:
                results.append(
                    Found(
                        ref=docs.exact_ref(chosen), name=doc.name, doc_type=chosen.doc_type, excerpt=excerpt(doc, query)
                    )
                )
        return Search(results=tuple(results), partial=found.partial, more=found.more)
