"""Read a distributed world edition and its public document identities from Markdown."""

from collections.abc import Sequence
from pathlib import PurePosixPath

from fireside_kernel.errors import ValidationError
from fireside_kernel.front_matter import split_front_matter
from fireside_kernel.text import normalize_name

from fireside_authoring.markdown.entry import EntryFile, parse_entry_file
from fireside_authoring.markdown.module import add_folder
from fireside_models.ids import EntityId, WorldId, stable_id
from fireside_models.world import Entity, TreeNode, WorldEdition, WorldSnapshot


def folder_documents(
    entries: Sequence[EntryFile], world_id: WorldId
) -> tuple[tuple[Entity, ...], tuple[TreeNode, ...]]:
    folders: dict[tuple[str, ...], str] = {}
    tree: list[TreeNode] = []
    documents = []
    seen_paths: set[tuple[tuple[str, ...], str]] = set()
    for entry in entries:
        folder_parts = PurePosixPath(entry.filename).parts[:-1]
        surfaces = [normalize_name(n) for n in (entry.name, *entry.aliases)]
        folder_key = (tuple(normalize_name(part) for part in folder_parts), normalize_name(entry.name))
        if len(set(surfaces)) != len(surfaces) or folder_key in seen_paths:
            raise ValidationError("Duplicate document name in the same folder", {"file": entry.filename})
        seen_paths.add(folder_key)
        # Seats are module-local. A layout keeps its own image bindings.
        doc = Entity(
            id=EntityId(stable_id("ent", f"{world_id}/{entry.filename}")),
            container_id=world_id,
            name=entry.name,
            aliases=entry.aliases,
            doc_type=entry.doc_type,
            summary=entry.summary,
            attributes=entry.attributes,
            meta=entry.meta if entry.doc_type == "table_ui" else None,
            avatar_ref=entry.avatar_ref,
            body_markdown=entry.body,
        )
        parent = add_folder(PurePosixPath(entry.filename).parts[:-1], tree, folders)
        tree.append(TreeNode(id=doc.id, kind="file", parent_id=parent))
        documents.append(doc)
    return tuple(documents), tuple(tree)


def parse_world_folder(name: str, files: Sequence[tuple[str, str]]) -> WorldSnapshot:
    paths = dict(files)
    if "world.md" not in paths or len(paths) != len(files):
        raise ValidationError("Expected one world.md manifest and unique document paths")
    front, description = split_front_matter("world.md", paths.pop("world.md"))
    world_id = WorldId(stable_id("wld", f"samples/worlds/{name}"))
    docs, tree = folder_documents([parse_entry_file(p, s) for p, s in paths.items()], world_id)
    edition = WorldEdition(
        world_id=world_id,
        name=str(front["title"]),
        rules=str(front.get("rules", "")),
        description=description.strip(),
        license_note=front.get("license"),
        file_tree=tree,
    )
    return WorldSnapshot(edition=edition, documents=tuple(sorted(docs, key=lambda d: d.id)))
