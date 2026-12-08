"""A game's frozen material read as one library: its module version, the worlds it binds and its rule snapshot.

The module version overrides the worlds it draws on. A world document that a module document refers to or rewrites
is read as that module document, under every name either of them goes by, so it is found and read once. Unrelated
documents that share a name stay distinct, and a reference that could mean several of them is turned down with
the exact reference of each.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from fireside_docs.body_images import project_images_for_play
from fireside_docs.wiki_grammar import link_target
from fireside_kernel.errors import ValidationError
from fireside_kernel.text import normalize_name

from fireside.models.document_index import RULE_DOC_TYPE, SnapshotKind, SnapshotRef
from fireside.models.module import ModuleContent
from fireside.models.rule import BASE_DOC_TYPES, RuleSnapshot
from fireside.models.world import Entity, LibraryEntry, document_paths

#: A path found in several layers reads the first of these that has it.
_LAYERS: tuple[SnapshotKind, ...] = ("module", "world", "rule")
#: The qualified references of earlier builds, still read without being asked for.
_QUALIFIER = re.compile(r"(rule|world)\s*:\s*(.*)", re.IGNORECASE | re.DOTALL)
#: One word before a colon of either width: a qualifier that was translated or made up.
_LABEL = re.compile(r"([^\s:\uff1a/]{1,16})\s*[:\uff1a]\s*(\S.*)", re.DOTALL)
_MARKUP = re.compile(r"[#*>`]")
_EXCERPT = 160


@dataclass(frozen=True, slots=True)
class LibraryDoc:
    """One document of the overlay and everything that reads it."""

    layer: SnapshotKind
    snapshot_id: str
    doc_id: str
    #: The type the document is found under; every rule document is found as `rule`.
    doc_type: str
    name: str
    #: The paths that read it, its own first: a directory path, and for world material `World/Name` and its
    #: snapshot and document ID.
    paths: tuple[str, ...]
    ids: tuple[str, ...]
    names: tuple[str, ...]
    aliases: tuple[str, ...]
    #: The frozen document where its layer is loaded whole; a world document is loaded once it is chosen.
    entity: Entity | None = field(default=None, compare=False)

    @property
    def path(self) -> str:
        return self.paths[0]


def snapshots(version_id: str, content: ModuleContent, rule_snapshot_id: str | None) -> tuple[SnapshotRef, ...]:
    """The immutable snapshots a game reads: its module version, the worlds that binds and its rule snapshot."""
    bound = [SnapshotRef(kind="module", id=version_id)]
    bound.extend(SnapshotRef(kind="world", id=source.snapshot_id) for source in content.sources)
    if rule_snapshot_id:
        bound.append(SnapshotRef(kind="rule", id=rule_snapshot_id))
    return tuple(bound)


def shadowed(content: ModuleContent) -> frozenset[tuple[str, str]]:
    """The world documents a module version refers to or rewrites, as (snapshot ID, document ID)."""
    return frozenset((e.source.snapshot_id, e.source.document_id) for e in content.entities if e.source)


def module_docs(version_id: str, content: ModuleContent, world: Sequence[LibraryEntry] = ()) -> list[LibraryDoc]:
    """A module version's documents. One that stands for a world document also answers to that document's
    references, so the original is never read beside it."""
    folders = document_paths(content.file_tree)
    bound = {source.snapshot_id: source.name for source in content.sources}
    originals = {(row.snapshot_id, row.document_id): row for row in world}
    docs: list[LibraryDoc] = []
    for entity in content.entities:
        paths = ["/".join((*folders.get(entity.id, ()), entity.name))]
        ids, names, aliases = [str(entity.id)], [entity.name], list(entity.aliases)
        source = entity.source
        if source is not None and source.snapshot_id in bound:
            paths += [f"{bound[source.snapshot_id]}/{entity.name}", f"{source.snapshot_id}/{source.document_id}"]
            ids.append(source.document_id)
            if (original := originals.get((source.snapshot_id, source.document_id))) is not None:
                paths.append(f"{original.world_name}/{original.name}")
                names.append(original.name)
                aliases.extend(original.aliases)
        docs.append(
            LibraryDoc(
                layer="module",
                snapshot_id=version_id,
                doc_id=entity.id,
                doc_type=entity.doc_type,
                name=entity.name,
                paths=tuple(dict.fromkeys(paths)),
                ids=tuple(ids),
                names=tuple(dict.fromkeys(names)),
                aliases=tuple(dict.fromkeys(aliases)),
                entity=entity,
            )
        )
    return docs


def world_docs(content: ModuleContent, world: Sequence[LibraryEntry]) -> list[LibraryDoc]:
    """The documents of the bound worlds that no module document stands for, each read as `World/Name`.

    A name a world uses more than once reads by its snapshot and document ID instead, as in the index.
    """
    hidden = shadowed(content)
    uses = Counter((row.snapshot_id, row.name.casefold()) for row in world)
    docs: list[LibraryDoc] = []
    for row in world:
        if (row.snapshot_id, row.document_id) in hidden:
            continue
        named, by_id = f"{row.world_name}/{row.name}", f"{row.snapshot_id}/{row.document_id}"
        unique = uses[row.snapshot_id, row.name.casefold()] == 1
        docs.append(
            LibraryDoc(
                layer="world",
                snapshot_id=row.snapshot_id,
                doc_id=row.document_id,
                doc_type=row.doc_type,
                name=row.name,
                paths=(named, by_id) if unique else (by_id, named),
                ids=(row.document_id,),
                names=(row.name,),
                aliases=row.aliases,
            )
        )
    return docs


def rule_docs(snapshot: RuleSnapshot) -> list[LibraryDoc]:
    """A rule snapshot's documents, each read by its path and all found under the one rule document type."""
    return [
        LibraryDoc(
            layer="rule",
            snapshot_id=snapshot.id,
            doc_id=doc.id,
            doc_type=RULE_DOC_TYPE,
            name=doc.name,
            paths=(doc.path,),
            ids=(doc.id,),
            names=(doc.name,),
            aliases=doc.aliases,
            entity=doc,
        )
        for doc in snapshot.documents
    ]


@dataclass(frozen=True, slots=True)
class Found:
    """A search result as the table shows it: the reference that reads the document, and what tells it apart."""

    ref: str
    name: str
    doc_type: str
    excerpt: str


@dataclass(frozen=True, slots=True)
class Search:
    """Search results, best first. `partial` results match only some of the query's words; `more` were cut off."""

    results: tuple[Found, ...] = ()
    partial: bool = False
    more: bool = False


# ---------------------------------------------------------------- reading a reference


def _clean(ref: str) -> str:
    """A reference as it is compared: a wiki link gives its target, and slashes around a path are dropped."""
    return link_target(ref.strip()).strip("/")


#: A path as the library holds it: its precedence, whether it is only a name, and the document it reads.
type _Entry = tuple[int, bool, LibraryDoc]


class Library:
    """The documents a game can read and what each reference reads: module version, bound worlds, rule snapshot.

    A path or a document ID reads the layer that overrides the others: module, then world, then rule. A name or an
    alias must belong to one document across all layers. A rule document outside every folder has its name for a
    path, so that path reads as a name; the path of a module document always reads that document, because the
    game's directory lists it.
    """

    def __init__(self, docs: Iterable[LibraryDoc]) -> None:
        self.docs = tuple(docs)
        self._keys = {(doc.layer, doc.snapshot_id, doc.doc_id): doc for doc in self.docs}
        self._paths: dict[str, list[_Entry]] = {}
        self._spelled: dict[str, list[_Entry]] = {}
        self._ids: dict[str, list[_Entry]] = {}
        self._names: dict[str, list[LibraryDoc]] = {}
        self._aliases: dict[str, list[LibraryDoc]] = {}
        for doc in self.docs:
            layer = _LAYERS.index(doc.layer)
            for position, path in enumerate(doc.paths):
                # A document's own path comes before the paths it answers to for another document.
                entry = (2 * layer + min(position, 1), doc.layer != "module" and "/" not in path, doc)
                self._paths.setdefault(path, []).append(entry)
                self._spelled.setdefault(normalize_name(path), []).append(entry)
            for position, doc_id in enumerate(doc.ids):
                self._ids.setdefault(doc_id, []).append((2 * layer + min(position, 1), False, doc))
            for key in dict.fromkeys(map(normalize_name, doc.names)):
                self._names.setdefault(key, []).append(doc)
            for key in dict.fromkeys(map(normalize_name, doc.aliases)):
                self._aliases.setdefault(key, []).append(doc)

    def get(self, snapshot: SnapshotRef, key: str) -> LibraryDoc | None:
        """The document a snapshot holds under this key, unless a module document stands for it."""
        return self._keys.get((snapshot.kind, snapshot.id, key))

    def at(self, ref: str) -> LibraryDoc | None:
        """The module document whose own path this is, without looking at names or at any other layer."""
        found = [doc for rank, _, doc in self._paths.get(_clean(ref), ()) if rank == 0]
        return found[0] if len(found) == 1 else None

    def _lookup(self, query: str, layer: SnapshotKind | None = None) -> list[LibraryDoc]:
        """The documents a reference could read, by the strongest way it reads any: one, none or several.

        A path as written, then a path in other spelling, then a document ID read the first layer that has it.
        A name, and failing that an alias, reads every document that goes by it. Within one layer, which a
        qualified reference names, a path without folders is a path like any other.
        """
        key = normalize_name(query)
        for entries in (self._paths.get(query, ()), self._spelled.get(key, ()), self._ids.get(query, ())):
            exact = [
                (rank, doc) for rank, name_only, doc in entries if (doc.layer == layer if layer else not name_only)
            ]
            if exact:
                first = min(rank for rank, _ in exact)
                return list(dict.fromkeys(doc for rank, doc in exact if rank == first))
        for labelled in (self._names, self._aliases):
            if named := [doc for doc in labelled.get(key, ()) if layer is None or doc.layer == layer]:
                return named
        return []

    def _read(self, given: str) -> tuple[list[LibraryDoc], str]:
        """What a cleaned reference could read, and the reference without the qualifier of earlier builds.

        The whole reference is tried first, so a name that holds a colon reads. `rule:` and `world:` then look in
        that layer, and in every layer when it has no such document.
        """
        if found := self._lookup(given):
            return found, given
        if (qualified := _QUALIFIER.fullmatch(given)) is None:
            return [], given
        query = qualified[2].strip().strip("/")
        if not query:
            return [], ""
        layer: SnapshotKind = "rule" if qualified[1].lower() == "rule" else "world"
        return self._lookup(query, layer) or self._lookup(query), query

    def find(self, ref: str) -> LibraryDoc | None:
        """The document a reference reads, or None when it reads none; one that several share is refused."""
        given = _clean(ref)
        found = self._lookup(given) if given else []
        if len(found) > 1:
            raise self._ambiguous(given, found)
        return found[0] if found else None

    def resolve(self, ref: str) -> LibraryDoc:
        """The document a reference reads: a path, a document ID, a unique name or a unique alias.

        No qualifier is needed. Every refusal says what kind it is: a reference several documents share, a label
        in front of the name, or no such document.
        """
        given = _clean(ref)
        found, plain = self._read(given) if given else ([], "")
        if len(found) == 1:
            return found[0]
        if found:
            raise self._ambiguous(given, found)
        if not plain:
            raise ValidationError("Supply a document path or name.")
        if plain == given and (label := _LABEL.fullmatch(given)) is not None:
            name = json.dumps(label[2].strip(), ensure_ascii=False)
            raise ValidationError(
                f"Document references take no prefix, and {given!r} begins with one ({label[1]!r}). Pass the plain "
                f"name or path instead, {name}, or find the document with search_docs({name}, doc_type=...)."
            )
        raise ValidationError(
            f"No document of this game matches {plain!r}. Find it with search_docs(query), narrowing with one of "
            "available_doc_types when you know its type, then read it by the ref that search returns."
        )

    def exact_ref(self, doc: LibraryDoc) -> str:
        """The reference that reads this document and no other: its path wherever that does, else its path with
        its layer in front, its snapshot and document ID, or its document ID."""
        forms = [doc.path]
        if doc.layer != "module":
            forms.append(f"{doc.layer}:{doc.path}")
        if doc.layer == "world":
            forms.append(f"{doc.snapshot_id}/{doc.doc_id}")
        forms.append(doc.doc_id)
        for form in forms:
            found, _ = self._read(_clean(form))
            if len(found) == 1 and found[0] is doc:
                return form
        return doc.path

    def _ambiguous(self, given: str, found: Sequence[LibraryDoc]) -> ValidationError:
        choices = [{"ref": self.exact_ref(doc), "doc_type": doc.doc_type} for doc in found]
        return ValidationError(
            f"{given!r} matches {len(choices)} documents. Use the exact ref of the one you mean: "
            f"{json.dumps(choices, ensure_ascii=False)}.",
            {"candidates": choices},
        )


def library(
    version_id: str, content: ModuleContent, world: Sequence[LibraryEntry], rule: RuleSnapshot | None
) -> Library:
    """Everything a game can read: its module version over the documents of its bound worlds over its rules."""
    return Library(
        (
            *module_docs(version_id, content, world),
            *world_docs(content, world),
            *(rule_docs(rule) if rule is not None else ()),
        )
    )


# ---------------------------------------------------------------- document types


@dataclass(frozen=True, slots=True)
class DocType:
    """A document type the overlay holds, as the game reference lists it."""

    key: str
    label: str
    description: str = ""

    def view(self) -> dict[str, str]:
        described = {"description": self.description} if self.description else {}
        return {"doc_type": self.key, "label": self.label, **described}


def doc_types(content: ModuleContent, world_types: Iterable[str], rule: RuleSnapshot | None) -> tuple[DocType, ...]:
    """The document types a game's material has, in a fixed order: those of its module and world documents by
    key, labelled as its rules define them, then `rule` when its rule snapshot holds documents."""
    defined = {normalize_name(d.key): d for d in (*BASE_DOC_TYPES, *(rule.doc_types if rule else ()))}
    keys = sorted({entity.doc_type for entity in content.entities} | set(world_types))
    types = [
        DocType(key=key, label=definition.label, description=definition.description)
        if (definition := defined.get(normalize_name(key))) is not None
        else DocType(key=key, label=key)
        for key in keys
    ]
    if rule is not None and rule.documents and RULE_DOC_TYPE not in keys:
        types.append(DocType(key=RULE_DOC_TYPE, label="Rule", description=f"The rule documents of {rule.title}"))
    return tuple(types)


def checked_doc_type(types: Sequence[DocType], given: str) -> str:
    """The key of the document type a filter names by key or label; an unknown one is refused with every key."""
    wanted = normalize_name(given)
    for item in types:
        if wanted in (normalize_name(item.key), normalize_name(item.label)):
            return item.key
    valid = ", ".join(item.key for item in types)
    raise ValidationError(
        f"No document of this game has doc_type {given!r}. Its available_doc_types are: {valid}. Pass one of "
        "them, or omit doc_type to search every type.",
        {"available_doc_types": [item.key for item in types]},
    )


# ---------------------------------------------------------------- excerpts


def _plain(markdown: str) -> str:
    return " ".join(_MARKUP.sub("", project_images_for_play(markdown)).split())


def _clip(text: str, start: int = 0) -> str:
    end = start + _EXCERPT
    return ("\u2026" if start else "") + text[start:end].strip() + ("\u2026" if end < len(text) else "")


def _position(text: str, query: str) -> int:
    """Where a query first shows in a text: one of its words, or failing that two neighbouring characters of a
    word written without spaces, as the index matches Chinese text."""
    folded = text.casefold()
    words = [word for word in re.findall(r"\w+", query.casefold()) if word]
    pairs = [word[i : i + 2] for word in words if not word.isascii() for i in range(len(word) - 1)]
    for term in (*words, *pairs):
        if (at := folded.find(term)) >= 0:
            return at
    return -1


def excerpt(doc: Entity, query: str) -> str:
    """A line that tells search results apart: the summary, else the body around the first match, else its start."""
    if summary := _plain(doc.summary):
        return _clip(summary)
    body = _plain(doc.body_markdown)
    if (at := _position(body, query)) >= 0:
        return _clip(body, max(0, at - 40))
    attributes = " ".join(
        f"{key}: {value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)}"
        for key, value in doc.attributes.items()
    )
    if (at := _position(attributes, query)) >= 0:
        return _clip(attributes, max(0, at - 40))
    return _clip(body)


__all__ = [
    "DocType",
    "Found",
    "Library",
    "LibraryDoc",
    "Search",
    "checked_doc_type",
    "doc_types",
    "excerpt",
    "library",
    "module_docs",
    "rule_docs",
    "shadowed",
    "snapshots",
    "world_docs",
]
