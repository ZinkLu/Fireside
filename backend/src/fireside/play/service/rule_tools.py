"""Query the exact rule snapshot pinned when the game was opened."""

from __future__ import annotations

import re

from fireside_docs.body_images import project_images_for_play
from fireside_ioc import BaseService
from fireside_kernel.errors import NotFound, ValidationError

from fireside.models.ids import EntityId, GameId
from fireside.models.module import ModuleContent
from fireside.models.rule import RuleSnapshot
from fireside.models.world import Entity, LibraryEntry
from fireside.store.repos.games import GameRepository
from fireside.store.repos.modules import ModuleVersionRepository
from fireside.store.repos.rules import RuleRepository
from fireside.store.repos.world import WorldRepository


def _searchable_entity(entity: Entity, *, for_play: bool) -> str:
    summary = project_images_for_play(entity.summary) if for_play else entity.summary
    body = project_images_for_play(entity.body_markdown) if for_play else entity.body_markdown
    return f"{entity.name} {entity.doc_type} {entity.aliases} {summary} {body} {entity.attributes}".casefold()


class RuleToolService(BaseService):
    games: GameRepository
    module_versions: ModuleVersionRepository
    worlds: WorldRepository
    rule_snapshots: RuleRepository

    async def snapshot(self, game_id: GameId) -> RuleSnapshot:
        game = await self.games.get(game_id)
        if game is None:
            raise NotFound("game", game_id)
        snapshot = await self.rule_snapshots.get(game.rule_snapshot_id) if game.rule_snapshot_id else None
        if snapshot is None:
            raise ValidationError("No rule snapshot is bound to this game.")
        return snapshot

    async def search(self, game_id: GameId, query: str, *, for_play: bool = False) -> str:
        paths = await self.search_paths(game_id, query, for_play=for_play)
        return "\n".join(paths) or "No matching rule documents."

    async def search_paths(self, game_id: GameId, query: str, *, for_play: bool = False) -> list[str]:
        snapshot = await self.snapshot(game_id)
        paths = await self.rule_snapshots.search(snapshot.id, query)
        if for_play and paths:
            words = [w.casefold() for w in re.findall(r"\w+", query)[:12]]
            filtered: list[str] = []
            for path in paths:
                doc = snapshot.document(path)
                if doc is None:
                    continue
                haystack = f"{doc.path} {doc.name} {project_images_for_play(doc.body_markdown)}".casefold()
                if all(word in haystack for word in words):
                    filtered.append(path)
            paths = filtered
        return list(paths)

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

    async def search_world(self, game_id: GameId, query: str, *, for_play: bool = False) -> list[LibraryEntry]:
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
            if all(t in _searchable_entity(e, for_play=for_play) for t in terms)
        ]
        matches = await self.worlds.search_sources(tuple(labels), query, 40 + len(refs))
        for r in matches:
            if (r.snapshot_id, r.document_id) in refs:
                continue
            if for_play and terms:
                doc = await self.worlds.source_document(r.snapshot_id, r.document_id)
                if doc is None or not all(t in _searchable_entity(doc, for_play=True) for t in terms):
                    continue
            results.append(r)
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
