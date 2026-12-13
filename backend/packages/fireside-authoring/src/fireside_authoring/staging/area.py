"""Per-turn authoring staging area facade backed by isolated Loro forks and a virtual directory tree."""

from __future__ import annotations

from collections import OrderedDict, defaultdict
from collections.abc import Awaitable, Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime

from fireside_docs.body_images import extract_body_asset_ids
from fireside_docs.document import (
    DocumentLinkTarget,
    DocumentNode,
    LinkCatalog,
    bind_document_links,
    document_from_markdown,
    validate_document,
)
from fireside_docs.fork import DocumentFork
from fireside_kernel.errors import ValidationError
from pydantic import JsonValue

from fireside_authoring.staging.compile import (
    build_completion_check,
    compile_operations,
    compile_proposal,
    summarize_changes,
)
from fireside_authoring.staging.edit import (
    TextEdit,
    apply_edit_step,
    apply_insert,
    changed_line_window,
    document_diff_lines,
    edit_notices,
    extract_wiki_links,
    format_edit_echo,
    merge_patch,
    normalization_notice,
    outline_from_markdown,
    validate_attributes_schema,
    validate_doc_name_and_aliases,
    validate_edit_batch,
)
from fireside_authoring.staging.tree import (
    TreeBatchState,
    TreeIndex,
    TreeOperationInput,
    apply_tree_batch,
    build_tree_index,
    check_unique_name_in_folder,
    discard_doc_from_tree_ops,
    doc_path,
    folder_card,
    folder_parts_of,
    format_tree_echo,
    resolve_document_key,
    resolve_folder,
)
from fireside_authoring.validation import validate_operations
from fireside_authoring.workspace import ReadLedger, WorkspaceView, clip, compact, fit_metadata
from fireside_models.authoring import MAX_PROPOSAL_OPERATIONS, AuthoringTarget, Citation, Operation, Proposal, Snapshot
from fireside_models.ids import AuthoringSessionId, EntityId
from fireside_models.rule import DocumentTypeSchema, RuleDocumentSchema
from fireside_models.world import Entity, StoredBody, TableUiMeta, TreeNode

BodyLoader = Callable[[EntityId], Awaitable[StoredBody | None]]

# Retained internal aliases for callers and tests that construct staging tree state directly.
_TreeBatchState = TreeBatchState
_TreeIndex = TreeIndex


@dataclass(frozen=True, kw_only=True)
class StagingLimits:
    max_write_calls: int = 30
    max_documents: int = MAX_PROPOSAL_OPERATIONS
    max_created: int = 10
    max_staged_chars: int = 150_000
    max_tree_ops: int = 200
    max_single_write_chars: int = 8_000
    max_edits_per_call: int = 20
    max_body_update_bytes: int = 1_048_576
    warn_failures: int = 3
    lock_failures: int = 5
    max_clean_forks: int = 30


@dataclass
class StagedBody:
    entity_id: EntityId
    fork: DocumentFork | None
    base_frontiers: bytes
    base_markdown: str
    current_markdown: str
    dirty: bool = False
    version: int = 0
    linked_temp_ids: set[str] = field(default_factory=set)


@dataclass
class StagedFields:
    meta: TableUiMeta | None = None
    name: str | None = None
    doc_type: str | None = None
    summary: str | None = None
    aliases: tuple[str, ...] | None = None
    attributes: dict[str, JsonValue] | None = None

    def is_empty(self) -> bool:
        return (
            self.meta is None
            and self.name is None
            and self.doc_type is None
            and self.summary is None
            and self.aliases is None
            and self.attributes is None
        )


@dataclass
class StagedCreation:
    temp_id: str
    name: str
    doc_type: str
    summary: str
    aliases: tuple[str, ...]
    attributes: dict[str, JsonValue]
    folder_id: str | None
    fork: DocumentFork
    current_markdown: str
    meta: TableUiMeta | None = None
    version: int = 0
    linked_temp_ids: set[str] = field(default_factory=set)


@dataclass(frozen=True, kw_only=True)
class StagedDocument:
    """Unified view of an existing or newly created document with staged changes applied."""

    key: str
    is_new: bool
    staged: bool
    name: str
    doc_type: str
    summary: str
    aliases: tuple[str, ...]
    attributes: dict[str, JsonValue]
    body_markdown: str
    base_markdown: str
    path: str
    folder_parts: tuple[str, ...]
    base_entity: Entity | None = None

    @property
    def body_lines(self) -> int:
        return self.body_markdown.count("\n") + 1 if self.body_markdown else 0


class StagingArea:
    """Isolated per-reply staging area over Loro document forks and virtual workspace state."""

    def __init__(
        self,
        *,
        view: WorkspaceView,
        schema: RuleDocumentSchema,
        load_body: BodyLoader | None = None,
        reply_origin: str = "authoring:staging",
        limits: StagingLimits | None = None,
    ) -> None:
        self.view = view
        self.schema = schema
        self._load_body = load_body
        self.reply_origin = reply_origin
        self.limits = limits or StagingLimits()

        self.bodies: dict[EntityId, StagedBody] = {}
        self._clean_fork_order: OrderedDict[EntityId, None] = OrderedDict()
        self.fields: dict[EntityId, StagedFields] = {}
        self.creations: OrderedDict[str, StagedCreation] = OrderedDict()
        self._new_doc_counter = 0

        self.tree_nodes: list[TreeNode] = list(view.snapshot.world.file_tree)
        self._new_folder_counter = 0
        self.new_folder_real_ids: dict[str, str] = {}
        self.tree_ops: list[dict[str, JsonValue]] = []
        self.tree_depends_on: set[str] = set()
        self.tree_referenced_existing: set[str] = set()

        self.workspace_fields: dict[str, str] = {}

        self.write_calls = 0
        self.staged_chars = 0
        self._failures: dict[str, int] = defaultdict(int)
        self._locked_docs: set[str] = set()

    # ------------------------------------------------------------------
    # Virtual tree indexing and resolution (delegated to staging_tree)
    # ------------------------------------------------------------------

    def _effective_name(self, doc_key: str) -> str:
        if doc_key in self.creations:
            return self.creations[doc_key].name
        entity = self.view.entities[doc_key]
        staged = self.fields.get(entity.id)
        return staged.name if staged and staged.name is not None else entity.name

    def _effective_doc_type(self, doc_key: str) -> str:
        if doc_key in self.creations:
            return self.creations[doc_key].doc_type
        entity = self.view.entities[doc_key]
        staged = self.fields.get(entity.id)
        return staged.doc_type if staged and staged.doc_type is not None else entity.doc_type

    def _effective_summary(self, doc_key: str) -> str:
        if doc_key in self.creations:
            return self.creations[doc_key].summary
        entity = self.view.entities[doc_key]
        staged = self.fields.get(entity.id)
        return staged.summary if staged and staged.summary is not None else entity.summary

    def _effective_aliases(self, doc_key: str) -> tuple[str, ...]:
        if doc_key in self.creations:
            return self.creations[doc_key].aliases
        entity = self.view.entities[doc_key]
        staged = self.fields.get(entity.id)
        return staged.aliases if staged and staged.aliases is not None else entity.aliases

    def _effective_attributes(self, doc_key: str) -> dict[str, JsonValue]:
        if doc_key in self.creations:
            return dict(self.creations[doc_key].attributes)
        entity = self.view.entities[doc_key]
        staged = self.fields.get(entity.id)
        return dict(staged.attributes) if staged and staged.attributes is not None else dict(entity.attributes)

    def _all_doc_keys(self) -> list[str]:
        return [*self.view.entities.keys(), *self.creations.keys()]

    def _tree_index(self, nodes: Sequence[TreeNode] | None = None) -> TreeIndex:
        return build_tree_index(self.tree_nodes if nodes is None else nodes, self._all_doc_keys())

    def _folder_parts_of(self, doc_key: str, index: TreeIndex | None = None) -> tuple[str, ...]:
        return folder_parts_of(doc_key, index or self._tree_index())

    def doc_path(self, doc_key: str, index: TreeIndex | None = None) -> str:
        return doc_path(doc_key, self._effective_name, index or self._tree_index())

    def folder_card(self, folder_id: str, index: TreeIndex | None = None) -> dict[str, object]:
        return folder_card(folder_id, index or self._tree_index())

    def document_card(self, doc: StagedDocument) -> dict[str, object]:
        meta = self.creations[doc.key].meta if doc.is_new else self.fields.get(EntityId(doc.key), StagedFields()).meta
        if meta is None and doc.base_entity and isinstance(doc.base_entity.meta, TableUiMeta):
            meta = doc.base_entity.meta
        return {
            "id": doc.key,
            **({"meta": meta.model_dump()} if meta else {}),
            "name": clip(doc.name, 120),
            "type": clip(doc.doc_type, 64),
            "path": clip(doc.path, 240),
            "summary": clip(doc.summary, 80),
            "body_lines": doc.body_lines,
            "body_chars": len(doc.body_markdown),
            "has_image": bool(
                (doc.base_entity.avatar_ref if doc.base_entity is not None else None)
                or extract_body_asset_ids(doc.body_markdown)
            ),
            **({"staged": True} if doc.staged else {}),
        }

    def resolve_folder(self, ref: str, *, allow_unfiled: bool = True, index: TreeIndex | None = None) -> str:
        return resolve_folder(ref, index or self._tree_index(), allow_unfiled=allow_unfiled)

    def resolve_document_key(self, ref: str, *, index: TreeIndex | None = None) -> str:
        return resolve_document_key(
            ref,
            all_doc_keys=self._all_doc_keys(),
            creation_keys=self.creations,
            existing_keys=self.view.entities,
            effective_name=self._effective_name,
            idx=index or self._tree_index(),
        )

    def link_catalog(self) -> LinkCatalog:
        idx = self._tree_index()
        targets = [
            DocumentLinkTarget(
                entity_id=doc_key,
                name=self._effective_name(doc_key),
                folder=self._folder_parts_of(doc_key, idx),
                aliases=self._effective_aliases(doc_key),
            )
            for doc_key in self._all_doc_keys()
        ]
        return LinkCatalog(targets)

    # ------------------------------------------------------------------
    # Loro fork management
    # ------------------------------------------------------------------

    async def _ensure_body(self, entity_id: EntityId) -> StagedBody:
        existing = self.bodies.get(entity_id)
        if existing is not None:
            if existing.fork is None:
                # Rehydrate evicted clean fork at the exact recorded base frontiers.
                stored = await self._load_body(entity_id) if self._load_body is not None else None
                entity = self.view.entities[entity_id]
                catalog = self.link_catalog()
                fork = DocumentFork.from_stored(
                    stored.snapshot if stored else b"",
                    stored.updates if stored else (),
                    catalog=catalog,
                    markdown_fallback=entity.body_markdown,
                )
                existing.fork = fork
                self._touch_clean_fork(entity_id)
            elif not existing.dirty:
                self._touch_clean_fork(entity_id)
            return existing

        entity = self.view.entities[entity_id]
        stored = await self._load_body(entity_id) if self._load_body is not None else None
        catalog = self.link_catalog()
        fork = DocumentFork.from_stored(
            stored.snapshot if stored else b"",
            stored.updates if stored else (),
            catalog=catalog,
            markdown_fallback=entity.body_markdown,
        )
        staged = StagedBody(
            entity_id=entity_id,
            fork=fork,
            base_frontiers=fork.base_frontiers,
            base_markdown=fork.base_markdown,
            current_markdown=fork.base_markdown,
        )
        self.bodies[entity_id] = staged
        self._touch_clean_fork(entity_id)
        return staged

    def _touch_clean_fork(self, entity_id: EntityId) -> None:
        self._clean_fork_order.pop(entity_id, None)
        self._clean_fork_order[entity_id] = None
        while len(self._clean_fork_order) > self.limits.max_clean_forks:
            oldest, _ = self._clean_fork_order.popitem(last=False)
            body = self.bodies.get(oldest)
            if body is not None and not body.dirty:
                body.fork = None

    def document_name(self, doc_key: str) -> str:
        """Return the current effective title of a staged or existing document key."""
        return self._effective_name(doc_key)

    def _build_document(self, doc_key: str, *, index: TreeIndex | None = None) -> StagedDocument:
        idx = index or self._tree_index()
        if doc_key in self.creations:
            created = self.creations[doc_key]
            return StagedDocument(
                key=created.temp_id,
                is_new=True,
                staged=True,
                name=created.name,
                doc_type=created.doc_type,
                summary=created.summary,
                aliases=created.aliases,
                attributes=dict(created.attributes),
                body_markdown=created.current_markdown,
                base_markdown="",
                path=self.doc_path(created.temp_id, idx),
                folder_parts=self._folder_parts_of(created.temp_id, idx),
            )
        entity = self.view.entities[doc_key]
        body = self.bodies.get(entity.id)
        fields = self.fields.get(entity.id)
        current_md = body.current_markdown if body is not None else entity.body_markdown
        base_md = body.base_markdown if body is not None else entity.body_markdown
        staged = bool((body and body.dirty) or (fields and not fields.is_empty()))
        return StagedDocument(
            key=entity.id,
            is_new=False,
            staged=staged,
            name=self._effective_name(entity.id),
            doc_type=self._effective_doc_type(entity.id),
            summary=self._effective_summary(entity.id),
            aliases=self._effective_aliases(entity.id),
            attributes=self._effective_attributes(entity.id),
            body_markdown=current_md,
            base_markdown=base_md,
            path=self.doc_path(entity.id, idx),
            folder_parts=self._folder_parts_of(entity.id, idx),
            base_entity=entity,
        )

    async def load_document(self, ref: str) -> StagedDocument:
        """Resolve a document and ensure its Loro fork is initialized before reading or editing."""
        doc_key = self.resolve_document_key(ref)
        if doc_key not in self.creations:
            await self._ensure_body(EntityId(doc_key))
        return self._build_document(doc_key)

    def list_folder_children(self, folder: str = "") -> tuple[str, list[str], TreeIndex]:
        idx = self._tree_index()
        resolved = self.resolve_folder(folder, allow_unfiled=True, index=idx)
        return resolved, list(idx.children.get(resolved, ())), idx

    def iter_documents(self, doc_type: str = "", folder: str = "") -> Iterator[StagedDocument]:
        idx = self._tree_index()
        parent = self.resolve_folder(folder, allow_unfiled=True, index=idx)
        prefix = idx.folder_paths[parent] + "/" if parent else ""
        for doc_key in self._all_doc_keys():
            doc = self._build_document(doc_key, index=idx)
            if (not doc_type or doc.doc_type == doc_type) and (not prefix or doc.path.startswith(prefix)):
                yield doc

    # ------------------------------------------------------------------
    # Guardrails & failure tracking
    # ------------------------------------------------------------------

    def _staged_operation_count(
        self,
        *,
        adding_existing_doc: EntityId | None = None,
        adding_creation: bool = False,
        adding_tree: bool = False,
        adding_workspace: bool = False,
    ) -> int:
        modified_existing = {eid for eid, body in self.bodies.items() if body.dirty} | {
            eid for eid, fld in self.fields.items() if not fld.is_empty()
        }
        if adding_existing_doc is not None:
            modified_existing.add(adding_existing_doc)
        total = len(self.creations) + int(adding_creation) + len(modified_existing)
        if self.tree_ops or adding_tree:
            total += 1
        if self.workspace_fields or adding_workspace:
            total += 1
        return total

    def _charge_write_call(self) -> None:
        """Consume one write call from the per-turn budget, including calls that later fail validation."""
        if self.write_calls >= self.limits.max_write_calls:
            raise ValidationError(
                f"Write call limit ({self.limits.max_write_calls}) reached for this reply. "
                "Call view_changes to inspect staged edits and finish your answer."
            )
        self.write_calls += 1

    def _begin_write(
        self,
        doc_key: str | None = None,
        *,
        adding_existing_doc: EntityId | None = None,
        adding_creation: bool = False,
        adding_tree: bool = False,
        adding_workspace: bool = False,
    ) -> None:
        if doc_key is not None and doc_key in self._locked_docs:
            raise ValidationError(
                f'Writes to "{self._effective_name(doc_key)}" are locked after '
                f"{self.limits.lock_failures} consecutive failures. Call view_changes or discard_changes."
            )
        if adding_creation and len(self.creations) >= self.limits.max_created:
            raise ValidationError(f"Creation limit ({self.limits.max_created} new documents per reply) reached.")
        max_ops = min(self.limits.max_documents, MAX_PROPOSAL_OPERATIONS)
        if (
            self._staged_operation_count(
                adding_existing_doc=adding_existing_doc,
                adding_creation=adding_creation,
                adding_tree=adding_tree,
                adding_workspace=adding_workspace,
            )
            > max_ops
        ):
            raise ValidationError(
                f"Staged change limit ({max_ops} operations per reply) reached. "
                "Finish with the current staged edits or discard_changes on unneeded documents."
            )

    def _record_failure(self, doc_key: str, exc: ValidationError) -> ValidationError:
        count = self._failures[doc_key] + 1
        self._failures[doc_key] = count
        if count >= self.limits.lock_failures:
            self._locked_docs.add(doc_key)
            return ValidationError(
                f"{exc.message}\nWrites to this document are now locked after "
                f"{count} consecutive failures. Call view_changes or discard_changes.",
                exc.details,
            )
        if count >= self.limits.warn_failures:
            return ValidationError(
                f"{exc.message}\nYou have failed {count} consecutive edits on this document. "
                "Call read_document and view_changes before retrying.",
                exc.details,
            )
        return exc

    def _record_success(self, doc_key: str) -> None:
        self._failures[doc_key] = 0

    def _check_staged_chars(self, additional: int) -> None:
        if self.staged_chars + additional > self.limits.max_staged_chars:
            raise ValidationError(
                f"Staged character budget ({self.limits.max_staged_chars:,} chars) exceeded. "
                "Finish with the current staged changes or discard_changes."
            )

    def _commit_body(
        self,
        doc: StagedDocument,
        step_trees: Sequence[DocumentNode],
        *,
        tool_name: str,
        written_md: str,
        added_chars: int,
    ) -> tuple[str, list[str]]:
        """Commit validated AST step(s) onto the fork, enforce delta size, and return (canonical_md, unresolved)."""
        catalog = self.link_catalog()
        fork: DocumentFork
        if doc.is_new:
            created = self.creations[doc.key]
            fork = created.fork
            previous_md = created.current_markdown
            previous_links = set(created.linked_temp_ids)
        else:
            body = self.bodies[EntityId(doc.key)]
            if body.fork is None:
                raise RuntimeError(f"Staged fork missing for document {doc.key}")
            fork = body.fork
            previous_md = body.current_markdown
            previous_links = set(body.linked_temp_ids)

        last_tree = step_trees[-1]
        for idx, tree in enumerate(step_trees, start=1):
            fork.commit_tree(tree, origin=self.reply_origin, message=f"{tool_name}:{doc.key}:{idx}")

        if not doc.is_new:
            delta = fork.export_delta()
            if len(delta) > self.limits.max_body_update_bytes:
                prev_tree = bind_document_links(
                    document_from_markdown(previous_md), catalog, current_folder=doc.folder_parts
                )
                fork.commit_tree(prev_tree, origin=self.reply_origin, message=f"{tool_name}:rollback")
                raise ValidationError(
                    f'Staged delta for "{doc.name}" exceeded the {self.limits.max_body_update_bytes:,} byte limit.'
                )

        canonical_md = fork.project(catalog)
        linked_temps, unresolved = extract_wiki_links(last_tree)
        if doc.is_new:
            created = self.creations[doc.key]
            prev_ver = created.version
            created.current_markdown = canonical_md
            created.version += 1
            created.linked_temp_ids = linked_temps
            try:
                self._validate_current_staging()
            except BaseException:
                prev_tree = bind_document_links(
                    document_from_markdown(previous_md), catalog, current_folder=doc.folder_parts
                )
                fork.commit_tree(prev_tree, origin=self.reply_origin, message=f"{tool_name}:rollback")
                created.current_markdown = previous_md
                created.version = prev_ver
                created.linked_temp_ids = previous_links
                raise
        else:
            body = self.bodies[EntityId(doc.key)]
            prev_dirty, prev_ver = body.dirty, body.version
            body.current_markdown = canonical_md
            body.dirty = canonical_md != body.base_markdown
            body.version += 1
            body.linked_temp_ids = linked_temps if body.dirty else previous_links
            try:
                self._validate_current_staging()
            except BaseException:
                prev_tree = bind_document_links(
                    document_from_markdown(previous_md), catalog, current_folder=doc.folder_parts
                )
                fork.commit_tree(prev_tree, origin=self.reply_origin, message=f"{tool_name}:rollback")
                body.current_markdown = previous_md
                body.dirty = prev_dirty
                body.version = prev_ver
                body.linked_temp_ids = previous_links
                raise
            if body.dirty:
                self._clean_fork_order.pop(EntityId(doc.key), None)
        self.staged_chars += added_chars
        return canonical_md, unresolved

    def _parse_and_bind(self, markdown: str, doc_folder: tuple[str, ...]) -> DocumentNode:
        catalog = self.link_catalog()
        tree = bind_document_links(document_from_markdown(markdown), catalog, current_folder=doc_folder)
        return validate_document(tree)

    # ------------------------------------------------------------------
    # Write tool implementations
    # ------------------------------------------------------------------

    async def edit_document(
        self,
        doc_ref: str,
        edits: Sequence[TextEdit],
        *,
        ledger: ReadLedger,
        page_limit: int,
    ) -> str:
        self._charge_write_call()
        if not edits or len(edits) > self.limits.max_edits_per_call:
            raise ValidationError(f"Provide between 1 and {self.limits.max_edits_per_call} edits.")
        doc = await self.load_document(doc_ref)
        self._begin_write(doc.key, adding_existing_doc=None if doc.is_new else EntityId(doc.key))

        try:
            self._check_staged_chars(validate_edit_batch(edits, self.limits.max_single_write_chars))
            working_md = doc.body_markdown
            saved_cov = ledger.snapshot_coverage(doc.key)
            step_markdowns: list[str] = []
            replacements = added_chars = removed_chars = 0
            try:
                for idx, item in enumerate(edits, start=1):
                    prefix = f"Edit #{idx}: " if len(edits) > 1 else ""
                    working_md, count, added, removed = apply_edit_step(
                        doc.key, doc.name, doc.is_new, working_md, item, prefix, ledger
                    )
                    replacements += count
                    added_chars += added
                    removed_chars += removed
                    step_markdowns.append(working_md)
                step_trees = [self._parse_and_bind(md, doc.folder_parts) for md in step_markdowns]
            except BaseException:
                ledger.restore_coverage(doc.key, saved_cov)
                raise

            canonical_md, unresolved = self._commit_body(
                doc, step_trees, tool_name="edit_document", written_md=working_md, added_chars=added_chars
            )
            window = changed_line_window(doc.body_markdown, canonical_md)
            notices = edit_notices(working_md, canonical_md, unresolved)
            plural = "replacement" if replacements == 1 else "replacements"
            header = (
                f'Staged edit to "{clip(doc.name, 80)}" ({clip(doc.path, 120)}). '
                f"{replacements} {plural}, +{added_chars}/-{removed_chars} chars."
            )
            echo, echoed = format_edit_echo(header, canonical_md, window, notices, page_limit)
            ledger.restore_coverage(doc.key, saved_cov)
            ledger.shift_after_edit(doc.key, doc.body_markdown, canonical_md, echoed_lines=echoed)
            self._record_success(doc.key)
            return echo
        except ValidationError as exc:
            raise self._record_failure(doc.key, exc) from exc

    async def insert_text(
        self,
        doc_ref: str,
        text: str,
        position: str,
        *,
        ledger: ReadLedger,
        page_limit: int,
    ) -> str:
        self._charge_write_call()
        doc = await self.load_document(doc_ref)
        self._begin_write(doc.key, adding_existing_doc=None if doc.is_new else EntityId(doc.key))

        try:
            if not text.strip():
                raise ValidationError("Inserted text cannot be empty.")
            if len(text) > self.limits.max_single_write_chars:
                raise ValidationError(
                    f"Inserted text exceeds {self.limits.max_single_write_chars:,} chars. "
                    "Split long additions into multiple insert_text calls."
                )
            self._check_staged_chars(len(text))
            if not doc.is_new and not ledger.has_read_document(doc.key):
                raise ValidationError(
                    f'Read "{doc.name}" with read_document(doc="{doc.key}") at least once before calling insert_text.'
                )

            current_md = doc.body_markdown
            next_md = apply_insert(current_md, text, position, doc.name)
            tree = self._parse_and_bind(next_md, doc.folder_parts)
            canonical_md, unresolved = self._commit_body(
                doc, (tree,), tool_name="insert_text", written_md=next_md, added_chars=len(text)
            )
            window = changed_line_window(current_md, canonical_md)
            notices = edit_notices(next_md, canonical_md, unresolved)
            header = (
                f'Staged insertion into "{clip(doc.name, 80)}" ({clip(doc.path, 120)}) '
                f"at {clip(position, 60)}. +{len(text)} chars."
            )
            echo, echoed = format_edit_echo(header, canonical_md, window, notices, page_limit)
            ledger.shift_after_edit(doc.key, current_md, canonical_md, echoed_lines=echoed)
            self._record_success(doc.key)
            return echo
        except ValidationError as exc:
            raise self._record_failure(doc.key, exc) from exc

    def _replace_body(
        self, doc: StagedDocument, content: str, ledger: ReadLedger, tool_name: str
    ) -> tuple[str, list[str]]:
        if len(content) > self.limits.max_single_write_chars:
            raise ValidationError(
                f"Content exceeds {self.limits.max_single_write_chars:,} chars. "
                "Use edit_document or insert_text to write in segments."
            )
        self._check_staged_chars(len(content))
        if not doc.is_new:
            if len(doc.body_markdown) > self.limits.max_single_write_chars:
                raise ValidationError(
                    f'"{doc.name}" has {len(doc.body_markdown):,} chars. '
                    "Use edit_document or insert_text for targeted changes."
                )
            unread_line = ledger.first_unread_line(doc.key, doc.body_markdown)
            if unread_line is not None:
                raise ValidationError(
                    f'Read all of "{doc.name}" before calling {tool_name} '
                    f'(first unread line: {unread_line}). Call read_document(doc="{doc.key}", '
                    f"start_line={unread_line}) first, or use edit_document/insert_text."
                )

        tree = self._parse_and_bind(content, doc.folder_parts)
        return self._commit_body(doc, (tree,), tool_name=tool_name, written_md=content, added_chars=len(content))

    async def write_document(
        self,
        doc_ref: str,
        content: str,
        *,
        ledger: ReadLedger,
        page_limit: int,
    ) -> str:
        self._charge_write_call()
        doc = await self.load_document(doc_ref)
        self._begin_write(doc.key, adding_existing_doc=None if doc.is_new else EntityId(doc.key))

        try:
            canonical_md, unresolved = self._replace_body(doc, content, ledger, "write_document")
            window = changed_line_window(doc.body_markdown, canonical_md)
            notices = edit_notices(content, canonical_md, unresolved)
            header = (
                f'Staged full write to "{clip(doc.name, 80)}" ({clip(doc.path, 120)}). '
                f"{len(canonical_md)} chars ({canonical_md.count(chr(10)) + 1 if canonical_md else 0} lines)."
            )
            echo, _ = format_edit_echo(header, canonical_md, window, notices, page_limit)
            ledger.mark_all_read(doc.key, canonical_md)
            self._record_success(doc.key)
            return echo
        except ValidationError as exc:
            raise self._record_failure(doc.key, exc) from exc

    def create_document(
        self,
        *,
        name: str,
        doc_type: str = "text",
        content: str = "",
        folder: str = "",
        summary: str = "",
        aliases: Sequence[str] = (),
        attributes: dict[str, JsonValue] | None = None,
        meta: TableUiMeta | None = None,
        ledger: ReadLedger,
        page_limit: int,
    ) -> str:
        self._charge_write_call()
        self._begin_write(adding_creation=True)
        if len(content) > self.limits.max_single_write_chars:
            raise ValidationError(
                f"Initial content exceeds {self.limits.max_single_write_chars:,} chars. "
                "Create the document with the first section and append the rest with insert_text(position='end')."
            )
        clean_name, clean_aliases = validate_doc_name_and_aliases(name, aliases)
        definition = self.schema.doc_type(doc_type)
        if definition is None:
            valid_types = ", ".join(spec.key for spec in self.schema.doc_types)
            raise ValidationError(f'Unknown document type "{doc_type}". Valid types: {valid_types}')
        attrs = dict(attributes or {})
        validate_attributes_schema(definition, attrs)

        idx = self._tree_index()
        folder_id = self.resolve_folder(folder, allow_unfiled=False, index=idx) if folder else ""
        if folder_id and not ledger.has_seen(folder_id):
            raise ValidationError(f'Folder "{folder}" has not been inspected in this reply. Call list_folder first.')
        parent_id: str | None = folder_id or None
        check_unique_name_in_folder(
            clean_name, parent_id, all_doc_keys=self._all_doc_keys(), effective_name=self._effective_name, idx=idx
        )
        self._check_staged_chars(len(content) + len(summary) + len(clean_name))

        folder_parts = tuple(idx.folder_paths[folder_id].split("/")) if folder_id else ()
        temp_id = f"new:{self._new_doc_counter + 1}"

        # Temporarily insert creation so links resolve against snapshot ∪ creations.
        fork = DocumentFork.empty()
        creation = StagedCreation(
            meta=meta,
            temp_id=temp_id,
            name=clean_name,
            doc_type=definition.key,
            summary=summary,
            aliases=clean_aliases,
            attributes=attrs,
            folder_id=parent_id,
            fork=fork,
            current_markdown="",
        )
        self.creations[temp_id] = creation
        self.tree_nodes.append(TreeNode(id=temp_id, kind="file", parent_id=parent_id))
        try:
            tree = self._parse_and_bind(content, folder_parts)
            if content:
                fork.commit_tree(tree, origin=self.reply_origin, message=f"create_document:{temp_id}")
            canonical_md = fork.project(self.link_catalog())
            linked_temps, unresolved = extract_wiki_links(tree)
            linked_temps.discard(temp_id)
            creation.current_markdown = canonical_md
            creation.linked_temp_ids = linked_temps
            self._validate_current_staging()
        except BaseException:
            self.creations.pop(temp_id, None)
            self.tree_nodes.pop()
            raise

        self._new_doc_counter += 1
        self.staged_chars += len(content) + len(summary) + len(clean_name)
        ledger.mark_all_read(temp_id, canonical_md)
        ledger.mark_seen(temp_id)

        path = self.doc_path(temp_id)
        notices: list[str] = []
        if content:
            if norm_notice := normalization_notice(content, canonical_md):
                notices.append(norm_notice)
        for link in unresolved[:5]:
            notices.append(f"[links] [[{link}]] does not match any document and will stay unresolved.")
        line_count = canonical_md.count("\n") + 1 if canonical_md else 0
        header = (
            f'Staged new document "{clip(clean_name, 80)}" (id={temp_id}, type={definition.key}, '
            f"path={clip(path, 120)}). {len(canonical_md)} chars, {line_count} lines."
        )
        window = (1, min(line_count, 12)) if line_count else (1, 0)
        echo, _ = format_edit_echo(header, canonical_md, window, notices, page_limit)
        return echo

    def _resolve_doc_type_schema(self, doc: StagedDocument, next_type: str) -> DocumentTypeSchema:
        definition = self.schema.doc_type(next_type)
        if definition is not None:
            return definition
        if doc.base_entity and doc.base_entity.source and next_type == doc.base_entity.doc_type:
            return DocumentTypeSchema(key=next_type, label=next_type)
        valid_types = ", ".join(spec.key for spec in self.schema.doc_types)
        raise ValidationError(f'Unknown document type "{next_type}". Valid types: {valid_types}')

    def _apply_staged_fields(
        self,
        doc: StagedDocument,
        *,
        clean_name: str,
        doc_type_key: str,
        next_summary: str,
        clean_aliases: tuple[str, ...],
        next_attrs: dict[str, JsonValue],
        meta: TableUiMeta | None,
        supplied: tuple[bool, bool, bool, bool, bool],
    ) -> None:
        if doc.is_new:
            created = self.creations[doc.key]
            created.meta = meta or created.meta
            created.name, created.doc_type = clean_name, doc_type_key
            created.summary, created.aliases, created.attributes = next_summary, clean_aliases, next_attrs
            return
        entity = self.view.entities[doc.key]
        staged = self.fields.setdefault(entity.id, StagedFields())
        has_name, has_type, has_summary, has_aliases, has_attrs = supplied
        if has_name:
            staged.name = None if clean_name == entity.name else clean_name
        if has_type:
            staged.doc_type = None if doc_type_key == entity.doc_type else doc_type_key
        if has_summary:
            staged.summary = None if next_summary == entity.summary else next_summary
        if has_aliases:
            staged.aliases = None if clean_aliases == entity.aliases else clean_aliases
        if has_attrs:
            staged.attributes = None if next_attrs == entity.attributes else next_attrs
        if meta is not None:
            staged.meta = meta if entity.meta != meta else None
        if staged.is_empty():
            self.fields.pop(entity.id, None)

    async def set_document_fields(
        self,
        doc_ref: str,
        *,
        name: str | None = None,
        doc_type: str | None = None,
        summary: str | None = None,
        aliases: Sequence[str] | None = None,
        attributes: dict[str, JsonValue] | None = None,
        meta: TableUiMeta | None = None,
        body_markdown: str | None = None,
        ledger: ReadLedger,
        page_limit: int,
    ) -> str:
        self._charge_write_call()
        if all(value is None for value in (name, doc_type, summary, aliases, attributes, meta, body_markdown)):
            raise ValidationError("Supply at least one field to update.")
        doc_key = self.resolve_document_key(doc_ref)
        doc = self._build_document(doc_key) if body_markdown is None else await self.load_document(doc_key)
        self._begin_write(doc.key, adding_existing_doc=None if doc.is_new else EntityId(doc.key))

        try:
            if not doc.is_new and not ledger.has_read_header(doc.key):
                raise ValidationError(
                    f'Read the header of "{doc.name}" with read_document(doc="{doc.key}", start_line=1) '
                    "before calling set_document_fields."
                )
            clean_name, clean_aliases = validate_doc_name_and_aliases(
                doc.name if name is None else name, doc.aliases if aliases is None else aliases
            )
            definition = self._resolve_doc_type_schema(doc, doc.doc_type if doc_type is None else doc_type)
            if (meta is not None or body_markdown is not None) and definition.key != "table_ui":
                raise ValidationError("Only table_ui supports meta and body_markdown in set_document_fields")
            next_attrs = merge_patch(doc.attributes, attributes) if attributes is not None else dict(doc.attributes)
            validate_attributes_schema(definition, next_attrs)
            next_summary = doc.summary if summary is None else summary
            added = (
                (len(clean_name) if name is not None else 0)
                + (len(next_summary) if summary is not None else 0)
                + (len(compact(attributes)) if attributes is not None else 0)
            )
            self._check_staged_chars(added + len(body_markdown or ""))
            idx = self._tree_index()
            current_parent = idx.parents.get(doc.key, "")
            parent_id = None if (not current_parent or current_parent == idx.unfiled) else current_parent
            if name is not None:
                check_unique_name_in_folder(
                    clean_name,
                    parent_id,
                    all_doc_keys=self._all_doc_keys(),
                    effective_name=self._effective_name,
                    idx=idx,
                    exclude_doc_key=doc.key,
                )
            prev_created = (
                (
                    self.creations[doc.key].name,
                    self.creations[doc.key].doc_type,
                    self.creations[doc.key].summary,
                    self.creations[doc.key].aliases,
                    dict(self.creations[doc.key].attributes),
                    self.creations[doc.key].meta,
                )
                if doc.is_new
                else None
            )
            prev_existing = (
                replace(self.fields[EntityId(doc.key)])
                if (not doc.is_new and EntityId(doc.key) in self.fields)
                else None
            )
            self._apply_staged_fields(
                doc,
                clean_name=clean_name,
                doc_type_key=definition.key,
                next_summary=next_summary,
                clean_aliases=clean_aliases,
                next_attrs=next_attrs,
                meta=meta,
                supplied=(
                    name is not None,
                    doc_type is not None,
                    summary is not None,
                    aliases is not None,
                    attributes is not None,
                ),
            )
            try:
                if body_markdown is None:
                    self._validate_current_staging()
                else:
                    canonical, _ = self._replace_body(doc, body_markdown, ledger, "set_document_fields")
                    ledger.mark_all_read(doc.key, canonical)
            except BaseException:
                if prev_created is not None:
                    created = self.creations[doc.key]
                    (
                        created.name,
                        created.doc_type,
                        created.summary,
                        created.aliases,
                        created.attributes,
                        created.meta,
                    ) = prev_created
                elif prev_existing is None:
                    self.fields.pop(EntityId(doc.key), None)
                else:
                    self.fields[EntityId(doc.key)] = prev_existing
                raise
            self.staged_chars += added
            self._record_success(doc.key)
            updated = self._build_document(doc.key)
            card: dict[str, object] = {
                **self.document_card(updated),
                "summary": clip(updated.summary, 300),
                "aliases": [clip(a, 80) for a in updated.aliases[:20]],
                "attributes": updated.attributes,
            }
            header = f'Staged field update to "{clip(updated.name, 80)}" ({clip(updated.path, 120)}).\n'
            result = header + compact(fit_metadata(card, max(64, page_limit - len(header))))
            return result[:page_limit]
        except ValidationError as exc:
            raise self._record_failure(doc.key, exc) from exc

    def edit_tree(
        self,
        operations: Sequence[TreeOperationInput],
        *,
        ledger: ReadLedger,
        page_limit: int,
    ) -> str:
        self._charge_write_call()
        if not operations:
            raise ValidationError("Supply at least one tree operation.")
        if len(self.tree_ops) + len(operations) > self.limits.max_tree_ops:
            raise ValidationError(f"Tree operation limit ({self.limits.max_tree_ops} per reply) exceeded.")
        self._begin_write(adding_tree=True)

        state = TreeBatchState(
            nodes=list(self.tree_nodes),
            folder_counter=self._new_folder_counter,
            new_folders=dict(self.new_folder_real_ids),
            ledger=ledger,
        )
        apply_tree_batch(
            state,
            operations,
            all_doc_keys=self._all_doc_keys(),
            creation_keys=self.creations,
            existing_keys=self.view.entities,
            effective_name=self._effective_name,
        )

        prev_nodes = list(self.tree_nodes)
        prev_counter = self._new_folder_counter
        prev_new_folders = dict(self.new_folder_real_ids)
        prev_ops_len = len(self.tree_ops)
        prev_depends = set(self.tree_depends_on)
        prev_referenced = set(self.tree_referenced_existing)
        self.tree_nodes = state.nodes
        self._new_folder_counter = state.folder_counter
        self.new_folder_real_ids = state.new_folders
        self.tree_ops.extend(state.ops)
        self.tree_depends_on.update(state.depends_on)
        self.tree_referenced_existing.update(state.referenced_existing)
        try:
            self._validate_current_staging()
        except BaseException:
            self.tree_nodes = prev_nodes
            self._new_folder_counter = prev_counter
            self.new_folder_real_ids = prev_new_folders
            del self.tree_ops[prev_ops_len:]
            self.tree_depends_on = prev_depends
            self.tree_referenced_existing = prev_referenced
            raise
        final_idx = self._tree_index()
        for temp_id, created in self.creations.items():
            parent = final_idx.parents.get(temp_id, "")
            created.folder_id = None if (not parent or parent == final_idx.unfiled) else parent
        for temp_folder_id, _ in state.created_folders:
            ledger.mark_seen(temp_folder_id)
        return format_tree_echo(
            state,
            final_idx,
            page_limit,
            document_card_for=lambda doc_key, idx: self.document_card(self._build_document(doc_key, index=idx)),
        )

    def set_workspace_fields(
        self,
        *,
        name: str | None = None,
        description: str | None = None,
        page_limit: int,
    ) -> str:
        self._charge_write_call()
        if name is None and description is None:
            raise ValidationError("Supply name and/or description to update workspace fields.")
        self._begin_write(adding_workspace=True)
        if name is not None:
            clean_name = name.strip()
            if not clean_name:
                raise ValidationError("Workspace name cannot be blank.")
            name = clean_name
        if description is not None and len(description) > self.limits.max_single_write_chars:
            raise ValidationError(f"Workspace description exceeds {self.limits.max_single_write_chars:,} chars.")
        added = (len(name) if name is not None else 0) + (len(description) if description is not None else 0)
        self._check_staged_chars(added)

        prev_workspace_fields = dict(self.workspace_fields)
        snapshot = self.view.snapshot
        if name is not None:
            if name == snapshot.name:
                self.workspace_fields.pop("name", None)
            else:
                self.workspace_fields["name"] = name
        if description is not None:
            if description == snapshot.description:
                self.workspace_fields.pop("description", None)
            else:
                self.workspace_fields["description"] = description
        try:
            self._validate_current_staging()
        except BaseException:
            self.workspace_fields = prev_workspace_fields
            raise
        self.staged_chars += added
        kind = "module" if snapshot.module else "world"
        card: dict[str, object] = {
            "kind": kind,
            "name": self.workspace_fields.get("name", snapshot.name),
            "description": clip(self.workspace_fields.get("description", snapshot.description), 400),
            "staged": bool(self.workspace_fields),
        }
        header = f"Staged {kind} metadata update.\n"
        result = header + compact(fit_metadata(card, max(64, page_limit - len(header))))
        return result[:page_limit]

    # ------------------------------------------------------------------
    # Inspection and rollback
    # ------------------------------------------------------------------

    def view_changes(self, doc_ref: str = "", *, offset: int = 0, page_limit: int) -> str:
        if offset < 0:
            raise ValidationError("Offset must be nonnegative.")
        if not doc_ref:
            return summarize_changes(
                has_changes=self.has_changes(),
                creations=self.creations,
                bodies=self.bodies,
                fields=self.fields,
                workspace_fields=self.workspace_fields,
                tree_ops=self.tree_ops,
                idx=self._tree_index(),
                doc_path_for=self.doc_path,
                build_doc=lambda eid, idx: self._build_document(eid, index=idx),
                offset=offset,
                page_limit=page_limit,
            )
        doc = self._build_document(self.resolve_document_key(doc_ref))
        diff_lines: list[str] = (
            document_diff_lines(
                path=doc.path,
                base_entity=doc.base_entity,
                name=doc.name,
                doc_type=doc.doc_type,
                summary=doc.summary,
                aliases=doc.aliases,
                attributes=doc.attributes,
                base_markdown=doc.base_markdown,
                body_markdown=doc.body_markdown,
            )
            if doc.staged
            else []
        )
        if not diff_lines:
            return f'No staged changes for "{doc.name}".'
        full_diff = "\n".join(diff_lines)
        if offset > len(full_diff):
            raise ValidationError("Offset is beyond the end of the diff.")
        chunk = full_diff[offset : offset + max(120, page_limit - 48)]
        end = offset + len(chunk)
        footer = f"\nContinue at offset={end}" if end < len(full_diff) else "\nEnd of diff"
        return chunk + footer

    def _discard_new_creation(self, doc_key: str, doc_name: str, ledger: ReadLedger) -> str:
        self.creations.pop(doc_key, None)
        self.tree_nodes = [n for n in self.tree_nodes if n.id != doc_key]
        self.tree_depends_on.discard(doc_key)
        self.tree_ops = discard_doc_from_tree_ops(self.tree_ops, doc_key)
        for body in self.bodies.values():
            body.linked_temp_ids.discard(doc_key)
        for other in self.creations.values():
            other.linked_temp_ids.discard(doc_key)
        ledger.discard_new_doc(doc_key)
        self._failures.pop(doc_key, None)
        self._locked_docs.discard(doc_key)
        return f'Discarded staged new document "{doc_name}" ({doc_key}).'

    def discard_changes(self, doc_ref: str, *, ledger: ReadLedger) -> str:
        doc_key = self.resolve_document_key(doc_ref)
        doc = self._build_document(doc_key)
        if doc.is_new:
            return self._discard_new_creation(doc_key, doc.name, ledger)
        entity_id = EntityId(doc_key)
        had_changes = False
        body = self.bodies.get(entity_id)
        if body is not None and body.dirty:
            if body.fork is not None:
                body.fork.reset()
            body.current_markdown = body.base_markdown
            body.dirty = False
            body.version += 1
            body.linked_temp_ids.clear()
            self._touch_clean_fork(entity_id)
            had_changes = True
        if self.fields.pop(entity_id, None) is not None:
            had_changes = True
        ledger.restore_base_coverage(doc_key)
        self._failures.pop(doc_key, None)
        if not had_changes:
            return f'No staged changes to discard for "{doc.name}".'
        return f'Discarded staged changes for "{doc.name}".'

    # ------------------------------------------------------------------
    # Completion check & proposal compilation (delegated to staging_compile)
    # ------------------------------------------------------------------

    def has_changes(self) -> bool:
        return bool(
            self.creations
            or any(b.dirty for b in self.bodies.values())
            or any(not f.is_empty() for f in self.fields.values())
            or self.tree_ops
            or self.workspace_fields
        )

    def completion_check(self, ledger: ReadLedger) -> Callable[[], Awaitable[str | None]]:
        return build_completion_check(
            snapshot=self.view.snapshot,
            bodies=self.bodies,
            fields=self.fields,
            tree_referenced_existing=self.tree_referenced_existing,
            effective_name=self._effective_name,
            has_changes=self.has_changes,
            compile_ops=self.compile_operations,
            ledger=ledger,
        )

    def compile_operations(self, snapshot: Snapshot) -> tuple[Operation, ...]:
        """Compile all staged changes into reviewable Operation objects with server-only CRDT/tree metadata."""
        return compile_operations(
            snapshot,
            entities=self.view.entities,
            creations=self.creations,
            bodies=self.bodies,
            fields=self.fields,
            workspace_fields=self.workspace_fields,
            tree_nodes=self.tree_nodes,
            tree_ops=self.tree_ops,
            tree_depends_on=self.tree_depends_on,
            new_folder_real_ids=self.new_folder_real_ids,
            max_body_update_bytes=self.limits.max_body_update_bytes,
        )

    def _validate_current_staging(self) -> None:
        """Immediately compile and validate current staged changes so invalid edits fail inside the tool call."""
        validate_operations(self.view.snapshot, self.compile_operations(self.view.snapshot))

    def to_proposal(
        self,
        snapshot: Snapshot,
        *,
        answer: str,
        target: AuthoringTarget,
        citations: tuple[Citation, ...],
        session_id: AuthoringSessionId | None,
        created_at: datetime,
    ) -> Proposal:
        """Compile all staged changes into a standard Proposal with server-only CRDT/tree metadata."""
        return compile_proposal(
            snapshot,
            self.compile_operations(snapshot),
            answer=answer,
            target=target,
            citations=citations,
            session_id=session_id,
            created_at=created_at,
        )


__all__ = [
    "BodyLoader",
    "StagedBody",
    "StagedCreation",
    "StagedDocument",
    "StagedFields",
    "StagingArea",
    "StagingLimits",
    "TextEdit",
    "TreeOperationInput",
    "_TreeBatchState",
    "_TreeIndex",
    "outline_from_markdown",
]
