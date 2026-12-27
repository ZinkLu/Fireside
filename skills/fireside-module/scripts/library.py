"""Read the selected local workshop through Fireside's repositories. Never acquire its writer lock."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fireside_kernel.config import fireside_home

from fireside_bootstrap.config import load_settings
from fireside_bootstrap.container import Container
from fireside_models.rule import resolve_rule_schema
from fireside_models.world import WorldEdition, WorldSnapshot, document_paths


@asynccontextmanager
async def workshop(home):
    home = fireside_home(home).resolve()
    # The catalog needs no model or credentials. Honor the workspace's storage settings.
    os.environ["FIRESIDE_MODEL"] = "test"
    container = Container(load_settings(home=home), read_only=True)
    if not container.db.path.is_file():
        raise ValueError(f"No Fireside database at {container.db.path}. Select an existing workspace with --home.")
    await container.start()
    try:
        yield container
    finally:
        await container.shutdown()


async def active(c, system, pin=None):
    rules = c.repos.rule_snapshots
    snapshot = await rules.get(pin) if pin else await rules.active(system)
    if snapshot is None or snapshot.system != system:
        raise ValueError(f"No matching rule edition for {system!r} ({pin or 'active'}). Run catalog.")
    return snapshot


async def world(c, key):
    source = await c.repos.worlds.get(key)
    if source is None or source.kind != "world":
        raise ValueError(f"Unknown public world {key!r}. Run catalog and use a world ID.")
    edition = WorldEdition(
        world_id=source.id,
        name=source.name,
        rules=source.rules,
        description=source.description,
        license_note=source.license_note,
        file_tree=source.file_tree,
    )
    # WorldService.pin also persists the edition. Compute the same binding in memory.
    docs = await c.repos.entities.list(key)
    return WorldSnapshot(edition=edition, documents=tuple(sorted(docs, key=lambda doc: doc.id)))


def schema(rule):
    if not rule:
        return resolve_rule_schema("")
    return resolve_rule_schema(rule.system, title=rule.title, extra_doc_types=rule.doc_types)


async def catalog(c):
    rules = await c.repos.rule_snapshots.list_rules()
    worlds = await c.repos.worlds.list()
    return {
        "home": str(c.home),
        "rules": [
            {
                "system": r.system,
                "title": r.title,
                "snapshot": r.active_snapshot_id,
                "types": [t.key for t in r.doc_types],
            }
            for r in rules
        ],
        "worlds": [
            {
                "id": w.id,
                "name": w.name,
                "rules": w.rules,
                "origin": w.origin.kind,
                "documents": sum(n.kind == "file" for n in w.file_tree),
                "description": w.description[:240],
                "license": w.license_note,
            }
            for w in worlds
        ],
    }


async def _source(c, args):
    if args.world:
        snapshot = await world(c, args.world)
        tree = snapshot.edition.file_tree
        base = {"world": snapshot.binding.model_dump(), "rules": snapshot.edition.rules}
    else:
        snapshot = await active(c, args.rules)
        tree = snapshot.file_tree
        base = {"rules": snapshot.system, "title": snapshot.title, "snapshot": snapshot.id}
    return base, snapshot.documents, document_paths(tree)


def _rank(doc, term):
    names = [name.casefold() for name in (doc.name, *doc.aliases)]
    if term in names:
        return 0
    if any(name.startswith(term) for name in names):
        return 1
    if any(term in name for name in names):
        return 2
    return 3


async def query(c, args):
    base, docs, paths = await _source(c, args)
    term = args.search.casefold()
    hits = []
    for doc in docs:
        path = "/".join((*paths.get(doc.id, ()), doc.name))
        if args.doc and args.doc not in (doc.id, path, doc.name):
            continue
        if args.type and doc.doc_type != args.type:
            continue
        haystack = "\n".join((path, *doc.aliases, doc.summary, doc.body_markdown))
        start = haystack.casefold().find(term)
        if start < 0:
            continue
        item = {"id": doc.id, "name": doc.name, "path": path, "type": doc.doc_type}
        if args.doc:
            item["document"] = doc.model_dump(mode="json")
        elif args.search:
            item["excerpt"] = haystack[max(0, start - 45) : start + 140]
        if getattr(doc, "core", False):
            item["core"] = True
        hits.append(((_rank(doc, term) if term else 0, not item.get("core"), path), item))
    if args.doc:
        if len(hits) != 1:
            raise ValueError(f"Expected one document, found {len(hits)}. Search first, then use its exact ID.")
        return base | hits[0][1]
    hits.sort(key=lambda hit: hit[0])
    stop = args.offset + args.limit
    return base | {
        "total": len(hits),
        "next_offset": stop if stop < len(hits) else None,
        "results": [item for _, item in hits[args.offset : stop]],
    }
