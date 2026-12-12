"""The SQLite FTS5 index over snapshot documents: tokens, match expressions, rows and offline maintenance.

`snapshot_document_fts` holds one write-once row per document of an immutable snapshot. SQLite's `unicode61`
tokenizer keeps a run of CJK characters as a single token, so text is tokenized here before it is stored and before
it is matched: CJK runs become overlapping 2-grams, everything else stays as written.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Any

from fireside_docs.body_images import project_images_for_play
from fireside_kernel.text import normalize_name
from pydantic import JsonValue
from sqlalchemy import (
    ColumnElement,
    Connection,
    Delete,
    Insert,
    Select,
    and_,
    case,
    column,
    delete,
    func,
    insert,
    literal,
    or_,
    select,
    table,
    text,
)

from fireside_models.document_index import (
    RULE_DOC_TYPE,
    DocumentHit,
    DocumentMatches,
    IndexDocument,
    IndexDrift,
    IndexRebuild,
    SnapshotRef,
)
from fireside_models.module import ModuleContent
from fireside_models.rule import RuleSnapshot
from fireside_models.world import Entity, WorldEdition, document_paths

#: Han, kana and Hangul: scripts written without spaces, which `unicode61` would keep as one token per run.
_CJK = (
    r"\u2e80-\u2fdf\u3005-\u3007\u3041-\u3096\u309d-\u309f\u30a1-\u30fa\u30fc-\u30ff"
    r"\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7a3\uf900-\ufaff\U00020000-\U0003134f"
)
_CJK_RUN = re.compile(f"[{_CJK}]+")
#: One unit of a query: a CJK run, or a word of any other letters and digits.
_QUERY_UNIT = re.compile(rf"[{_CJK}]+|(?:(?![{_CJK}])[^\W_])+")
_ASSET_REF = re.compile(r"(?:asset:)?med_[A-Za-z0-9_-]+")
#: A query is matched by its first units only, which bounds the match expression.
_MAX_UNITS = 12
_MAX_RUN = 32
#: Words at least this long also match the words they begin, so "test" finds "tests".
_PREFIX_LENGTH = 3
_KEY_SEPARATOR = "\x1f"

_FTS = table(
    "snapshot_document_fts",
    column("snapshot_kind"),
    column("snapshot_id"),
    column("doc_key"),
    column("doc_type"),
    column("ref"),
    column("name_keys"),
    column("name_tokens"),
    column("body_tokens"),
    # FTS5 addresses the index itself, for MATCH and for ranking, as a column named after the table.
    column("snapshot_document_fts"),
)
#: Name and alias hits outweigh body hits ten to one; the six leading columns are not indexed.
_RANK = func.bm25(_FTS.c.snapshot_document_fts, 0, 0, 0, 0, 0, 0, 10.0, 1.0)
#: Equal ranks fall back to the layer that overrides the others: module, then world, then rule.
_LAYER = case((_FTS.c.snapshot_kind == "module", 0), (_FTS.c.snapshot_kind == "world", 1), else_=2)


def _of(snapshot: SnapshotRef) -> ColumnElement[bool]:
    return and_(_FTS.c.snapshot_kind == snapshot.kind, _FTS.c.snapshot_id == snapshot.id)


def insert_rows() -> Insert:
    return insert(_FTS)


def delete_snapshot(snapshot: SnapshotRef) -> Delete:
    return delete(_FTS).where(_of(snapshot))


def is_indexed(snapshot: SnapshotRef) -> Select[int]:
    return select(literal(1)).select_from(_FTS).where(_of(snapshot)).limit(1)


def fts_text(value: str) -> str:
    """The text as stored: each CJK run becomes its overlapping 2-grams, closed by its last character.

    The closing character lets a single-character query find every occurrence by prefix: a character is either
    followed by another one, and so begins a 2-gram, or ends its run.
    """

    def grams(match: re.Match[str]) -> str:
        run = match.group()
        return " " + " ".join([*(run[i : i + 2] for i in range(len(run) - 1)), run[-1]]) + " "

    return _CJK_RUN.sub(grams, unicodedata.normalize("NFKC", value))


def match_expressions(query: str) -> tuple[str, ...]:
    """FTS5 expressions for a query, strictest first: every unit must match, then any of its tokens may.

    A unit is a word or a CJK run. A run matches as the phrase of its 2-grams, so it finds the run wherever it is
    written; a single CJK character and a longer word match by prefix. The second expression is absent when it
    would equal the first.
    """
    units = [m.group() for m in _QUERY_UNIT.finditer(unicodedata.normalize("NFKC", query))][:_MAX_UNITS]
    strict: list[str] = []
    loose: list[str] = []
    for unit in units:
        if not _CJK_RUN.fullmatch(unit):
            term = f'"{unit}" *' if len(unit) >= _PREFIX_LENGTH and not unit.isdigit() else f'"{unit}"'
            strict.append(term)
            loose.append(term)
        elif len(unit) == 1:
            strict.append(f'"{unit}" *')
            loose.append(f'"{unit}" *')
        else:
            grams = [unit[i : i + 2] for i in range(min(len(unit), _MAX_RUN) - 1)]
            strict.append('"' + " ".join(grams) + '"')
            loose.extend(f'"{gram}"' for gram in grams)
    if not strict:
        return ()
    loose = list(dict.fromkeys(loose))
    return (" AND ".join(strict),) if len(loose) == 1 else (" AND ".join(strict), " OR ".join(loose))


def _name_keys(names: Iterable[str]) -> str:
    """Normalized names between separators, so that one `instr` tells whether a query is exactly one of them."""
    keys = dict.fromkeys(key for name in names if (key := normalize_name(name)))
    return _KEY_SEPARATOR + _KEY_SEPARATOR.join(keys) + _KEY_SEPARATOR


def fts_rows(snapshot: SnapshotRef, documents: Iterable[IndexDocument]) -> list[dict[str, str]]:
    return [
        {
            "snapshot_kind": snapshot.kind,
            "snapshot_id": snapshot.id,
            "doc_key": doc.key,
            "doc_type": doc.doc_type,
            "ref": doc.ref,
            "name_keys": _name_keys((doc.name, *doc.aliases, doc.ref)),
            "name_tokens": fts_text(" / ".join((doc.name, *doc.aliases, *doc.folders))),
            "body_tokens": fts_text(doc.text),
        }
        for doc in documents
    ]


# ---------------------------------------------------------------- snapshot documents


def _attribute_text(attributes: Mapping[str, JsonValue]) -> str:
    return " ".join(
        f"{key} {value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)}"
        for key, value in attributes.items()
    )


def _searchable(entity: Entity) -> str:
    """Summary, body and attributes as the table reads them: image labels stay, asset references do not."""
    parts = (
        project_images_for_play(entity.summary),
        project_images_for_play(entity.body_markdown),
        _attribute_text(entity.attributes),
    )
    return _ASSET_REF.sub(" ", "\n".join(part for part in parts if part))


def module_documents(content: ModuleContent) -> list[IndexDocument]:
    """A module version's documents, each read back by its path."""
    folders = document_paths(content.file_tree)
    return [
        IndexDocument(
            key=entity.id,
            ref="/".join((*folders.get(entity.id, ()), entity.name)),
            doc_type=entity.doc_type,
            name=entity.name,
            aliases=entity.aliases,
            folders=folders.get(entity.id, ()),
            text=_searchable(entity),
        )
        for entity in content.play_entities
    ]


def world_documents(snapshot_id: str, edition: WorldEdition, documents: Sequence[Entity]) -> list[IndexDocument]:
    """A world snapshot's documents, each read back as `World/Name`.

    A name the world uses in several folders cannot be read back that way; such a document is read back by its
    snapshot and document ID instead.
    """
    folders = document_paths(edition.file_tree)
    documents = [d for d in documents if d.doc_type != "table_ui"]
    uses = Counter(doc.name.casefold() for doc in documents)
    return [
        IndexDocument(
            key=doc.id,
            ref=f"{edition.name}/{doc.name}" if uses[doc.name.casefold()] == 1 else f"{snapshot_id}/{doc.id}",
            doc_type=doc.doc_type,
            name=doc.name,
            aliases=doc.aliases,
            folders=folders.get(doc.id, ()),
            text=_searchable(doc),
        )
        for doc in documents
    ]


def rule_documents(snapshot: RuleSnapshot) -> list[IndexDocument]:
    """A rule snapshot's documents, each read back by its path and all found under the one rule document type."""
    return [
        IndexDocument(
            key=doc.id,
            ref=doc.path,
            doc_type=RULE_DOC_TYPE,
            name=doc.name,
            aliases=doc.aliases,
            folders=tuple(doc.path.split("/")[:-1]),
            text=_searchable(doc),
        )
        for doc in snapshot.play_documents
    ]


# ---------------------------------------------------------------- search


def search_statement(
    expression: str,
    snapshots: Sequence[SnapshotRef],
    *,
    query: str,
    doc_type: str | None,
    limit: int | None,
) -> Select[Any, Any, Any, Any, Any]:
    """One ranked search: exact name and alias hits first, then weighted BM25, then module, world and rule."""
    exact = _KEY_SEPARATOR + normalize_name(query) + _KEY_SEPARATOR
    statement = select(_FTS.c.snapshot_kind, _FTS.c.snapshot_id, _FTS.c.doc_key, _FTS.c.doc_type, _FTS.c.ref).where(
        _FTS.c.snapshot_document_fts.op("MATCH")(expression), or_(*(_of(snapshot) for snapshot in snapshots))
    )
    if doc_type is not None:
        statement = statement.where(_FTS.c.doc_type == doc_type)
    return statement.order_by(
        (func.instr(_FTS.c.name_keys, exact) > 0).desc(), _RANK, _LAYER, _FTS.c.ref, _FTS.c.doc_key
    ).limit(limit)


def matches(
    rows: Iterable[Sequence[Any]], *, exclude: Collection[tuple[str, str]], limit: int | None, partial: bool
) -> DocumentMatches:
    """Ranked rows as hits, without the excluded documents and cut to the limit."""
    hits = [
        DocumentHit(snapshot=SnapshotRef(kind=kind, id=sid), key=key, ref=ref, doc_type=doc_type)
        for kind, sid, key, doc_type, ref in rows
        if (sid, key) not in exclude
    ]
    kept = hits if limit is None else hits[:limit]
    return DocumentMatches(hits=tuple(kept), partial=partial, more=len(hits) > len(kept))


# ---------------------------------------------------------------- offline maintenance

#: The snapshots the index holds: every module version and world snapshot with documents, and each rule snapshot
#: with documents that a module version pins or a game binds. A rule workspace derives a new snapshot on every
#: edit, and those stay out of the index until a module version pins one.
_STORED = text(
    "SELECT 'module', id FROM module_versions WHERE json_array_length(content_json, '$.entities') > 0"
    " UNION ALL"
    " SELECT 'world', id FROM world_snapshots"
    " WHERE EXISTS (SELECT 1 FROM world_snapshot_documents d WHERE d.snapshot_id = world_snapshots.id)"
    " UNION ALL"
    " SELECT 'rule', id FROM rule_snapshots WHERE id IN ("
    "SELECT json_extract(content_json, '$.rule_snapshot_id') FROM module_versions"
    " UNION SELECT rule_snapshot_id FROM games)"
    " AND json_array_length(content_json, '$.documents') > 0"
)
_INDEXED = select(_FTS.c.snapshot_kind, _FTS.c.snapshot_id).distinct()


def _refs(rows: Iterable[Sequence[Any]]) -> list[SnapshotRef]:
    return [SnapshotRef(kind=kind, id=sid) for kind, sid in rows]


def stored_documents(conn: Connection, snapshot: SnapshotRef) -> list[IndexDocument]:
    """The documents of a stored snapshot, read from its own table; empty when the snapshot is gone."""
    if snapshot.kind == "module":
        content = conn.execute(
            text("SELECT content_json FROM module_versions WHERE id = :sid"), {"sid": snapshot.id}
        ).scalar_one_or_none()
        return module_documents(ModuleContent.model_validate_json(content)) if content else []
    if snapshot.kind == "rule":
        content = conn.execute(
            text("SELECT content_json FROM rule_snapshots WHERE id = :sid"), {"sid": snapshot.id}
        ).scalar_one_or_none()
        return rule_documents(RuleSnapshot.model_validate_json(content)) if content else []
    edition = conn.execute(
        text("SELECT edition_json FROM world_snapshots WHERE id = :sid"), {"sid": snapshot.id}
    ).scalar_one_or_none()
    if edition is None:
        return []
    documents = conn.execute(
        text("SELECT document_json FROM world_snapshot_documents WHERE snapshot_id = :sid ORDER BY document_id"),
        {"sid": snapshot.id},
    ).scalars()
    return world_documents(
        snapshot.id, WorldEdition.model_validate_json(edition), [Entity.model_validate_json(doc) for doc in documents]
    )


def index_stored(conn: Connection, snapshot: SnapshotRef) -> None:
    """Index a stored snapshot unless the index already holds it."""
    if conn.execute(is_indexed(snapshot)).first() is None:
        if rows := fts_rows(snapshot, stored_documents(conn, snapshot)):
            conn.execute(insert_rows(), rows)


def drift(conn: Connection) -> IndexDrift:
    """The stored snapshots the index lacks, and the snapshots it holds that are no longer stored or pinned."""
    stored = _refs(conn.execute(_STORED).all())
    indexed = _refs(conn.execute(_INDEXED).all())
    have, want = set(indexed), set(stored)
    missing = tuple(ref for ref in stored if ref not in have)
    return IndexDrift(
        missing=missing,
        stale=tuple(ref for ref in indexed if ref not in want),
        current=len(stored) - len(missing),
    )


def remove_stale(conn: Connection) -> int:
    """Remove the rows of snapshots that are no longer stored or pinned, and say how many snapshots went."""
    stale = drift(conn).stale
    for snapshot in stale:
        conn.execute(delete_snapshot(snapshot))
    return len(stale)


def rebuild(conn: Connection, *, full: bool = False) -> IndexRebuild:
    """Bring the index level with the stored snapshots; running it again changes nothing.

    By default only the difference is written: snapshots the index lacks are indexed and rows whose snapshot is
    gone are removed. A full rebuild empties the index first and indexes every snapshot again. A stored snapshot
    whose content cannot be read is left out and reported.
    """
    if full:
        conn.execute(delete(_FTS))
    found = drift(conn)
    for snapshot in found.stale:
        conn.execute(delete_snapshot(snapshot))
    unreadable: list[SnapshotRef] = []
    for snapshot in found.missing:
        try:
            index_stored(conn, snapshot)
        except ValueError:
            # Content the models no longer read cannot be played either. It is reported and the rest is indexed,
            # so one such row never keeps a workspace from upgrading.
            unreadable.append(snapshot)
    if full:
        # Merge the segments the rewrite left behind.
        conn.execute(insert(_FTS).values(snapshot_document_fts="optimize"))
    return IndexRebuild(
        indexed=len(found.missing) - len(unreadable),
        removed=len(found.stale),
        kept=found.current,
        unreadable=tuple(unreadable),
    )


__all__ = [
    "delete_snapshot",
    "drift",
    "fts_rows",
    "fts_text",
    "index_stored",
    "insert_rows",
    "is_indexed",
    "match_expressions",
    "matches",
    "module_documents",
    "rebuild",
    "remove_stale",
    "rule_documents",
    "search_statement",
    "stored_documents",
    "world_documents",
]
