from datetime import datetime
from typing import Self

from pydantic import JsonValue
from sqlalchemy import CheckConstraint, ForeignKey, Index, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from fireside.models.ids import EntityId, WorldId
from fireside.models.world import (
    DocumentMeta,
    DocumentSource,
    Entity,
    Origin,
    OriginKind,
    TreeNode,
    World,
    WorldEdition,
    WorldKind,
)
from fireside.store.orm.base import Base
from fireside.store.orm.types import JsonOf


class WorldEntity(Base):
    __tablename__ = "worlds"
    __table_args__ = (
        CheckConstraint("kind IN ('world','module','rule')", name="kind"),
        CheckConstraint("origin_kind IN ('blank','sample','imported','forked')", name="origin_kind"),
    )

    id: Mapped[WorldId] = mapped_column(primary_key=True)
    name: Mapped[str]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    rules: Mapped[str] = mapped_column(default="")
    description: Mapped[str] = mapped_column(default="", server_default=text("''"))
    kind: Mapped[WorldKind] = mapped_column(Text, default="world", server_default=text("'world'"))
    origin_kind: Mapped[OriginKind] = mapped_column(Text, default="blank", server_default=text("'blank'"))
    origin_source_ref: Mapped[str | None] = mapped_column(default=None)
    license_note: Mapped[str | None] = mapped_column(default=None)
    file_tree: Mapped[tuple[TreeNode, ...]] = mapped_column(
        "file_tree_json", JsonOf(tuple[TreeNode, ...]), default=(), server_default=text("'[]'")
    )

    def to_domain(self) -> World:
        return World(
            id=self.id,
            name=self.name,
            rules=self.rules,
            description=self.description,
            kind=self.kind,
            origin=Origin(kind=self.origin_kind, source_ref=self.origin_source_ref),
            license_note=self.license_note,
            file_tree=tuple(self.file_tree),
            created_at=self.created_at,
            updated_at=self.updated_at,
        )

    @classmethod
    def from_domain(cls, w: World) -> Self:
        return cls(
            id=w.id,
            name=w.name,
            created_at=w.created_at,
            updated_at=w.updated_at,
            rules=w.rules,
            description=w.description,
            kind=w.kind,
            origin_kind=w.origin.kind,
            origin_source_ref=w.origin.source_ref,
            license_note=w.license_note,
            file_tree=tuple(w.file_tree),
        )


class EntityEntity(Base):
    __tablename__ = "documents"
    __table_args__ = (
        Index("idx_document_container_name", "container_id", "name"),
        Index(
            "uq_world_reference",
            "container_id",
            "source_snapshot_id",
            "source_document_id",
            unique=True,
            sqlite_where=text("source_snapshot_id IS NOT NULL"),
        ),
    )
    id: Mapped[EntityId] = mapped_column(primary_key=True)
    container_id: Mapped[WorldId] = mapped_column(ForeignKey("worlds.id", ondelete="CASCADE"))
    name: Mapped[str]
    doc_type: Mapped[str]
    aliases: Mapped[tuple[str, ...]] = mapped_column("aliases_json", JsonOf(tuple[str, ...]))
    summary: Mapped[str]
    avatar_ref: Mapped[str | None]
    attributes: Mapped[dict[str, JsonValue]] = mapped_column("attributes_json", JsonOf(dict[str, JsonValue]))
    meta: Mapped[DocumentMeta | None] = mapped_column("meta_json", JsonOf(DocumentMeta), default=None)
    body_markdown: Mapped[str] = mapped_column(default="")
    body_loro: Mapped[bytes] = mapped_column(default=b"", server_default=text("X''"), deferred=True)

    source_snapshot_id: Mapped[str | None] = mapped_column(ForeignKey("world_snapshots.id"), default=None)
    source_document_id: Mapped[EntityId | None] = mapped_column(Text, default=None)
    overridden: Mapped[bool] = mapped_column(default=False, server_default=text("0"))

    def to_domain(self, original: Entity | None = None) -> Entity:
        source = None
        if self.source_snapshot_id and self.source_document_id:
            source = DocumentSource(
                snapshot_id=self.source_snapshot_id, document_id=self.source_document_id, overridden=self.overridden
            )
            if original is not None and not self.overridden:
                # A reference keeps the container's own typed metadata, such as a module's seat.
                return original.model_copy(
                    update={
                        "id": self.id,
                        "container_id": self.container_id,
                        "name": self.name,
                        "aliases": self.aliases,
                        "source": source,
                        "meta": self.meta,
                    }
                )
        return Entity(
            id=self.id,
            container_id=self.container_id,
            name=self.name,
            doc_type=self.doc_type,
            aliases=self.aliases,
            summary=self.summary,
            avatar_ref=self.avatar_ref,
            attributes=self.attributes,
            body_markdown=self.body_markdown,
            source=source,
            meta=self.meta,
        )

    @classmethod
    def from_domain(cls, entity: Entity) -> Self:
        return cls(
            id=entity.id,
            container_id=entity.container_id,
            name=entity.name,
            doc_type=entity.doc_type,
            aliases=entity.aliases,
            summary=entity.summary,
            avatar_ref=entity.avatar_ref,
            attributes=entity.attributes,
            meta=entity.meta or None,
            source_snapshot_id=entity.source.snapshot_id if entity.source else None,
            source_document_id=entity.source.document_id if entity.source else None,
            overridden=bool(entity.source and entity.source.overridden),
        )


class DocumentBodyUpdateEntity(Base):
    __tablename__ = "document_body_updates"
    __table_args__ = (Index("idx_document_body_updates_entity", "entity_id", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    entity_id: Mapped[EntityId] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    update_blob: Mapped[bytes]


class WorldSnapshotEntity(Base):
    __tablename__ = "world_snapshots"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    edition: Mapped[WorldEdition] = mapped_column("edition_json", JsonOf(WorldEdition))


class SourceDocumentEntity(Base):
    __tablename__ = "world_snapshot_documents"
    snapshot_id: Mapped[str] = mapped_column(ForeignKey("world_snapshots.id"), primary_key=True)
    document_id: Mapped[EntityId] = mapped_column(Text, primary_key=True)
    document: Mapped[Entity] = mapped_column("document_json", JsonOf(Entity))
