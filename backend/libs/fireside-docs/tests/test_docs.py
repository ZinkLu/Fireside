from __future__ import annotations

import pytest
from fireside_docs.application import COMPACT_THRESHOLD, DocumentBodyService
from fireside_docs.domain.collaboration import (
    BodyChanged,
    apply_update,
    export_snapshot,
    export_updates,
    initial_body_state,
    open_body,
    project,
    read_document,
    replace_markdown,
)
from fireside_docs.domain.document import (
    DocumentLinkTarget,
    DocumentMark,
    DocumentNode,
    LinkCatalog,
    bind_document_links,
    document_from_markdown,
    document_markdown,
    document_needs_source,
    remap_document_entity_ids,
    rename_document_links,
)
from fireside_docs.domain.ports import DocumentBodyRepository, StoredBody
from fireside_docs.domain.wiki_grammar import rename_links, targets
from fireside_ioc import ApplicationContainer
from fireside_kernel.errors import NotFound, ValidationError
from fireside_kernel.events import DomainEvent, EventCollector
from fireside_kernel.ids import EntityId


class _MemoryBodies:
    def __init__(self, initial: dict[EntityId, tuple[bytes, str]]) -> None:
        self.snapshots: dict[EntityId, bytes] = {k: v[0] for k, v in initial.items()}
        self.updates: dict[EntityId, list[bytes]] = {k: [] for k in initial}
        self.markdown: dict[EntityId, str] = {k: v[1] for k, v in initial.items()}

    async def load_body(self, entity_id: EntityId) -> StoredBody | None:
        if entity_id not in self.snapshots:
            return None
        return StoredBody(snapshot=self.snapshots[entity_id], updates=tuple(self.updates[entity_id]))

    async def append_update(self, entity_id: EntityId, update: bytes, markdown: str) -> int:
        self.updates.setdefault(entity_id, []).append(update)
        self.markdown[entity_id] = markdown
        return len(self.updates[entity_id])

    async def save_snapshot(self, entity_id: EntityId, snapshot: bytes, markdown: str) -> None:
        self.snapshots[entity_id] = snapshot
        self.updates[entity_id] = []
        self.markdown[entity_id] = markdown


class _Events:
    def __init__(self) -> None:
        self.collected: list[DomainEvent] = []

    def collect(self, event: DomainEvent) -> None:
        self.collected.append(event)


def test_markdown_parser_handles_rich_blocks_underscore_emphasis_and_wiki_links() -> None:
    original = (
        "# Greyport\n\n"
        "_**Surprise.**_ A _story_, __bold__, (_emphasis_), **[[Harbor|Old harbor]]**, "
        "and under_score with \\_literal\\_ and &amp;.\n\n"
        "- Harbor\n  - Lighthouse\n- City\n\n"
        "1. Arrive\n2. Explore\n\n"
        "> Quote\n\n"
        "```ts\nconst x = '<tag>';\n```\n\n"
        "| Location | Count |\n| --- | --- |\n| [[Bell]] | 3 |\n\n"
        "___"
    )
    tree = document_from_markdown(original)
    assert [b.type for b in tree.content] == [
        "heading",
        "paragraph",
        "bulletList",
        "orderedList",
        "blockquote",
        "codeBlock",
        "table",
        "horizontalRule",
    ]
    para = tree.content[1].content
    assert para[0] == DocumentNode(type="text", text="Surprise.", marks=(DocumentMark("bold"), DocumentMark("italic")))
    wiki = next(n for n in para if n.type == "wikiReference")
    assert wiki.attr("target") == "Harbor"
    assert wiki.marks == (DocumentMark("bold"),)
    assert wiki.content == (DocumentNode(type="text", text="Old harbor"),)

    rendered = document_markdown(tree)
    assert "under_score" in rendered
    assert "\\_literal\\_" in rendered
    assert "&amp;" in rendered
    assert "**[[Harbor|Old harbor]]**" in rendered
    assert document_from_markdown(rendered) == tree


def test_markdown_parser_isolates_unsupported_blocks_into_source_blocks() -> None:
    for block in ("![Map](map.png)", "<aside>Preserve HTML</aside>", "- [x] Found\n- [ ] Open"):
        source = f"# Greyport\n\nAn **intro** to [[Bell]].\n\n{block}\n\nFinal *line*."
        assert document_needs_source(source)
        tree = document_from_markdown(source)
        assert [b.type for b in tree.content] == ["heading", "paragraph", "sourceBlock", "paragraph"]
        assert tree.content[2].attr("markdown") == block
        assert document_markdown(tree) == source

    ref_source = "Opening [notes][src]\n\nEnding\n\n[src]: https://example.com"
    ref_tree = document_from_markdown(ref_source)
    assert [b.type for b in ref_tree.content] == ["sourceBlock"]
    assert ref_tree.content[0].attr("markdown") == ref_source


def test_loro_roundtrip_and_concurrent_merge_preserve_rich_nodes_and_character_ids() -> None:
    seed = initial_body_state("Bell 🔔 and **[[Harbor|the bay]]**")
    first = open_body(seed)
    second = open_body(seed)

    v1 = first.oplog_vv
    replace_markdown(first, "Ancient Bell 🔔 and **[[Harbor|the bay]]**")
    u1 = export_updates(first, v1)

    v2 = second.oplog_vv
    replace_markdown(second, "Bell 🔔 and **[[Harbor|the bay]]** rings")
    u2 = export_updates(second, v2)

    apply_update(first, u2)
    apply_update(second, u1)
    assert project(first) == project(second) == "Ancient Bell 🔔 and **[[Harbor|the bay]]** rings"
    assert read_document(first) == read_document(second)


def test_loro_invalid_update_raises_validation_error() -> None:
    doc = open_body(initial_body_state("Hello"))
    with pytest.raises(ValidationError):
        apply_update(doc, b"corrupt-loro-bytes")


def test_rename_updates_named_links_in_grammar_and_ast() -> None:
    body = "[[Bell]] and [[bell|toll]], `[[Bell]]` and \\[[Bell]]"
    assert list(targets(body)) == ["Bell", "bell"]
    assert rename_links(body, "Bell", "Tower") == "[[Tower]] and [[Tower|toll]], `[[Bell]]` and \\[[Bell]]"

    tree = document_from_markdown("See **[[Bell]]** and [[bell|toll]]")
    renamed = rename_document_links(tree, "Bell", "Tower")
    assert document_markdown(renamed) == "See **[[Tower]]** and [[Tower|toll]]"


def test_entity_id_links_disambiguate_same_named_folders_rename_and_remap() -> None:
    catalog = LinkCatalog(
        [
            DocumentLinkTarget(entity_id="ent_ch1", name="Map", folder=("Chapter 1",)),
            DocumentLinkTarget(entity_id="ent_ch2", name="Map", folder=("Chapter 2",)),
            DocumentLinkTarget(entity_id="ent_bell", name="Bell", folder=("Landmarks",), aliases=("Chime",)),
        ]
    )
    source = "Visit [[Chapter 1/Map]], [[Chapter 2/Map|South]], and [[Chime]]."
    parsed = document_from_markdown(source)
    bound = bind_document_links(parsed, catalog, current_folder=("Chapter 1",))

    refs = [n for n in bound.content[0].content if n.type == "wikiReference"]
    assert [r.attr("entityId") for r in refs] == ["ent_ch1", "ent_ch2", "ent_bell"]
    assert [r.attr("target") for r in refs] == ["Chapter 1/Map", "Chapter 2/Map", "Bell"]
    assert (
        document_markdown(bound, catalog=catalog)
        == "Visit [[Chapter 1/Map]], [[Chapter 2/Map|South]], and [[Bell|Chime]]."
    )

    # Renaming Chapter 1/Map only updates ent_ch1, never ent_ch2.
    renamed = rename_document_links(
        bound,
        "Map",
        "Chart",
        entity_id="ent_ch1",
        new_target="Chart",
        previous_path="Chapter 1/Map",
        unique_previous=False,
    )
    next_catalog = LinkCatalog(
        [
            DocumentLinkTarget(entity_id="ent_ch1", name="Chart", folder=("Chapter 1",)),
            DocumentLinkTarget(entity_id="ent_ch2", name="Map", folder=("Chapter 2",)),
            DocumentLinkTarget(entity_id="ent_bell", name="Bell", folder=("Landmarks",)),
        ]
    )
    assert document_markdown(renamed, catalog=next_catalog) == "Visit [[Chart]], [[Map|South]], and [[Bell|Chime]]."

    # Remapping entityIds across a world fork preserves structure and rewrites bound IDs.
    remapped = remap_document_entity_ids(bound, {"ent_ch1": "ent_fork1", "ent_ch2": "ent_fork2"})
    remapped_refs = [n for n in remapped.content[0].content if n.type == "wikiReference"]
    assert [r.attr("entityId") for r in remapped_refs] == ["ent_fork1", "ent_fork2", "ent_bell"]

    # Loro round-trip preserves entityId attributes.
    doc = open_body(initial_body_state(""))
    from fireside_docs.domain.collaboration import write_document

    write_document(doc, remapped)
    assert read_document(doc) == remapped


async def test_body_service_incremental_updates_and_compaction() -> None:
    eid = EntityId("ent_demo")
    repo = _MemoryBodies({eid: (initial_body_state("See [[Old]]"), "See [[Old]]")})
    events = _Events()
    container = ApplicationContainer()
    container.bind_instance(DocumentBodyRepository, repo)
    container.bind_instance(EventCollector, events)
    service = await container.load(DocumentBodyService)

    unchanged = await service.replace(eid, "See [[Old]]")
    assert unchanged.added_targets == frozenset()
    assert events.collected == []

    replaced = await service.replace(eid, "See [[Old]] and [[New]]")
    assert replaced.previous == "See [[Old]]"
    assert replaced.markdown == "See [[Old]] and [[New]]"
    assert replaced.added_targets == frozenset({"New"})
    assert len(events.collected) == 1 and isinstance(events.collected[0], BodyChanged)
    assert len(repo.updates[eid]) == 1

    client = open_body(await service.state(eid))
    vec = client.oplog_vv
    replace_markdown(client, "See [[Old]] and [[New]] with [[Tower]]")
    applied = await service.apply(eid, export_updates(client, vec))
    assert applied.markdown == "See [[Old]] and [[New]] with [[Tower]]"
    assert applied.added_targets == frozenset({"Tower"})
    assert repo.markdown[eid] == applied.markdown
    assert len(repo.updates[eid]) == 2

    # Compaction triggers once pending delta count reaches COMPACT_THRESHOLD.
    for i in range(COMPACT_THRESHOLD - 2):
        vec = client.oplog_vv
        replace_markdown(client, f"See [[Old]] step {i}")
        await service.apply(eid, export_updates(client, vec))
    assert repo.updates[eid] == []
    assert project(open_body(repo.snapshots[eid])) == f"See [[Old]] step {COMPACT_THRESHOLD - 3}"

    # Verify fresh snapshot reads cleanly.
    assert project(open_body(export_snapshot(open_body(await service.state(eid))))) == repo.markdown[eid]

    with pytest.raises(NotFound):
        await service.state(EntityId("ent_missing"))
