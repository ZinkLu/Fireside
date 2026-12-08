"""The documents of immutable snapshots as a full-text index stores and finds them."""

from __future__ import annotations

from typing import Literal

from fireside.models.base import FrozenModel

#: The immutable snapshots a game binds: a module version, a pinned world edition and a rule snapshot.
SnapshotKind = Literal["module", "world", "rule"]

#: The document type every document of a rule snapshot is found under, whatever its own type in the rule workspace.
RULE_DOC_TYPE = "rule"


class SnapshotRef(FrozenModel):
    """One immutable snapshot: a module version, a world snapshot or a rule snapshot, by its ID."""

    kind: SnapshotKind
    id: str


class IndexDocument(FrozenModel):
    """A snapshot document as the index receives it, with its text still unprocessed."""

    #: The document's ID inside its snapshot.
    key: str
    #: The reference that reads this document back within its snapshot.
    ref: str
    doc_type: str
    name: str
    aliases: tuple[str, ...] = ()
    #: The folders that hold the document, outermost first.
    folders: tuple[str, ...] = ()
    #: Summary, body and attribute text, free of asset references.
    text: str = ""


class DocumentHit(FrozenModel):
    """A document a search found, in rank order; the reader loads the document itself from its snapshot."""

    snapshot: SnapshotRef
    key: str
    ref: str
    doc_type: str


class DocumentMatches(FrozenModel):
    """Ranked hits of one search. `partial` hits match only some of the query's words; `more` were cut off."""

    hits: tuple[DocumentHit, ...] = ()
    partial: bool = False
    more: bool = False


class IndexDrift(FrozenModel):
    """How the index differs from the stored snapshots: those it lacks and those it holds without a snapshot."""

    missing: tuple[SnapshotRef, ...] = ()
    stale: tuple[SnapshotRef, ...] = ()
    #: Snapshots that are stored and indexed, as they should be.
    current: int = 0

    def __bool__(self) -> bool:
        return bool(self.missing or self.stale)


class IndexRebuild(FrozenModel):
    """What a rebuild did: snapshots indexed, snapshots removed and snapshots already in place."""

    indexed: int = 0
    removed: int = 0
    kept: int = 0
    #: Stored snapshots whose content could not be read; they stay out of the index.
    unreadable: tuple[SnapshotRef, ...] = ()
