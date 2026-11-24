from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Protocol

from fireside_docs.domain.wiki_grammar import link_target
from fireside_kernel.errors import ValidationError
from fireside_kernel.ids import RuleSnapshotId, WorldId
from fireside_kernel.text import normalize_name

from fireside_world.domain.doc_schemas import DocumentTypeSchema, RuleDocumentSchema
from fireside_world.domain.model import Entity, TreeNode
from fireside_world.domain.modules import document_paths

RULE_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")


def check_rule_id(system: str) -> str:
    if not RULE_ID.fullmatch(system):
        raise ValidationError("Invalid rule identifier", {"system": system})
    return system


@dataclass(frozen=True, kw_only=True)
class Rule:
    system: str
    title: str
    world_id: WorldId
    doc_types: tuple[DocumentTypeSchema, ...]
    active_snapshot_id: RuleSnapshotId | None = None


@dataclass(frozen=True, kw_only=True)
class RuleDocument(Entity):
    path: str

    @classmethod
    def of(cls, entity: Entity, path: str) -> RuleDocument:
        return cls(
            id=entity.id,
            container_id=entity.container_id,
            name=entity.name,
            doc_type=entity.doc_type,
            summary=entity.summary,
            avatar_ref=entity.avatar_ref,
            attributes=entity.attributes,
            aliases=entity.aliases,
            body_markdown=entity.body_markdown,
            path=path,
        )

    @property
    def core(self) -> bool:
        return self.attributes.get("core") is True


@dataclass(frozen=True, kw_only=True)
class RuleSnapshot:
    id: RuleSnapshotId
    system: str
    title: str
    fingerprint: str
    doc_types: tuple[DocumentTypeSchema, ...]
    file_tree: tuple[TreeNode, ...]
    documents: tuple[RuleDocument, ...]

    @property
    def core_markdown(self) -> str:
        return "\n\n".join(f"# {doc.name}\n\n{doc.body_markdown}" for doc in self.documents if doc.core)

    def document(self, reference: str) -> RuleDocument | None:
        for doc in self.documents:
            if doc.path == reference:
                return doc
        target = normalize_name(link_target(reference))
        matches = [d for d in self.documents if any(normalize_name(n) == target for n in (d.name, *d.aliases))]
        return matches[0] if len(matches) == 1 else None


def rule_fingerprint(
    system: str,
    title: str,
    doc_types: tuple[DocumentTypeSchema, ...],
    tree: tuple[TreeNode, ...],
    documents: tuple[RuleDocument, ...],
) -> str:
    by_id: dict[str, str] = {d.id: d.path for d in documents}
    directories = document_paths(tree, kind="folder")
    layout = [(n.kind, "/".join(directories[n.id]) if n.kind == "folder" else by_id[n.id]) for n in tree]
    logical_docs = [
        {k: v for k, v in asdict(d).items() if k not in {"id", "container_id", "source"}} for d in documents
    ]
    payload = {
        "system": system,
        "title": title,
        "doc_types": [asdict(dt) for dt in doc_types],
        "file_tree": layout,
        "documents": logical_docs,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class RuleSnapshotRepository(Protocol):
    async def archive(self, snapshot: RuleSnapshot) -> None: ...
    async def get(self, snapshot_id: RuleSnapshotId) -> RuleSnapshot | None: ...
    async def active(self, system: str) -> RuleSnapshot | None: ...
    async def search(self, snapshot_id: RuleSnapshotId, query: str) -> list[str]: ...
    async def read(self, snapshot_id: RuleSnapshotId, path: str) -> RuleDocument | None: ...
    async def document_schema(self, system: str) -> RuleDocumentSchema: ...
    async def rule(self, system: str) -> Rule | None: ...
    async def list_rules(self) -> Sequence[Rule]: ...
    async def save_rule(self, rule: Rule) -> None: ...
    async def refresh(self, container_id: WorldId) -> None: ...
