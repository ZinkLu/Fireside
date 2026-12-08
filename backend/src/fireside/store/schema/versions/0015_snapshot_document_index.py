"""Index the documents of immutable snapshots for full-text search.

- `snapshot_document_fts`: one write-once row per document of a module version, a world snapshot or a pinned rule
  snapshot. The six leading columns are stored without being indexed; `name_tokens` (name, aliases, folders) and
  `body_tokens` (summary, body, attributes) hold text that `fireside.store.document_fts` has already tokenized, with
  each CJK run as its overlapping 2-grams.
- It replaces `rule_document_fts`, which held every snapshot a rule workspace ever derived and matched no Chinese.
- The stored snapshots are indexed here with the projection the application uses, so the backfill and later writes
  agree; `fireside index rebuild` repeats it at any time. A revision that reshapes the table has to rebuild it
  itself, and this one must then stop filling it.
"""

from __future__ import annotations

import logging

from alembic import op

from fireside.store import document_fts

logger = logging.getLogger(__name__)

revision = "0015_snapshot_document_index"
down_revision = "0014_session_brief_seq"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE VIRTUAL TABLE snapshot_document_fts USING fts5("
        "snapshot_kind UNINDEXED, snapshot_id UNINDEXED, doc_key UNINDEXED, doc_type UNINDEXED, ref UNINDEXED, "
        "name_keys UNINDEXED, name_tokens, body_tokens, tokenize = 'unicode61 remove_diacritics 2')"
    )
    result = document_fts.rebuild(op.get_bind())
    for snapshot in result.unreadable:
        logger.warning("document index: skipped unreadable %s snapshot %s", snapshot.kind, snapshot.id)
    op.execute("DROP TABLE rule_document_fts")


def downgrade() -> None:
    raise NotImplementedError("Restore a backup to revert the snapshot document index.")
