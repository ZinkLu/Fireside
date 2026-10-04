"""创作会话 / 消息 / 提案按字段建列（0004 把整份领域对象存在 data_json 里）。

Revision ID: 0005_authoring_columns
Revises: 0004_world_authoring
Create Date: 2026-10-04

做法：旧表先改名 → 按新结构建表 → 用 ``json_extract`` 搬数据 → 删旧表 → 建索引。
SQLite 改名时会同步改写其它表里的外键引用；旧子表先删，删旧父表时已没有表引用它，不会触发级联。
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

logger = logging.getLogger(__name__)
revision: str = "0005_authoring_columns"
down_revision: str | None = "0004_world_authoring"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = ("authoring_messages", "authoring_proposals", "authoring_sessions")  # 子表在前


def _create_column_tables() -> None:
    op.create_table(
        "authoring_sessions",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("world_id", sa.Text(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
    )
    op.create_table(
        "authoring_proposals",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("world_id", sa.Text(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("session_id", sa.Text(), sa.ForeignKey("authoring_sessions.id", ondelete="CASCADE")),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("operations_json", sa.Text(), nullable=False),
        sa.Column("citations_json", sa.Text(), nullable=False),
        sa.Column("base_revision", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("applied_operation_indexes_json", sa.Text(), nullable=False),
        sa.Column("result_ids_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("resolved_at", sa.Text(), nullable=True),
        sa.CheckConstraint("status IN ('pending','applied','rejected')", name="status"),
        sa.CheckConstraint("revision >= 0", name="revision"),
        sa.CheckConstraint("json_valid(operations_json)", name="operations_json"),
        sa.CheckConstraint("json_valid(citations_json)", name="citations_json"),
        sa.CheckConstraint("json_valid(applied_operation_indexes_json)", name="applied_operation_indexes_json"),
        sa.CheckConstraint("json_valid(result_ids_json)", name="result_ids_json"),
    )
    op.create_table(
        "authoring_messages",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("session_id", sa.Text(), sa.ForeignKey("authoring_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("proposal_id", sa.Text(), sa.ForeignKey("authoring_proposals.id", ondelete="SET NULL")),
        sa.Column("citations_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.CheckConstraint("role IN ('user','assistant')", name="role"),
        sa.CheckConstraint("json_valid(citations_json)", name="citations_json"),
    )


def _create_blob_tables() -> None:
    """0004 的结构（只给 downgrade 用）。"""
    op.create_table(
        "authoring_sessions",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("world_id", sa.Text(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("updated_at", sa.Text(), nullable=False),
        sa.Column("data_json", sa.Text(), nullable=False),
        sa.CheckConstraint("json_valid(data_json)", name="data_json"),
    )
    op.create_table(
        "authoring_messages",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("session_id", sa.Text(), sa.ForeignKey("authoring_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("data_json", sa.Text(), nullable=False),
        sa.CheckConstraint("json_valid(data_json)", name="data_json"),
    )
    op.create_table(
        "authoring_proposals",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("world_id", sa.Text(), sa.ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False),
        sa.Column("session_id", sa.Text(), sa.ForeignKey("authoring_sessions.id", ondelete="CASCADE")),
        sa.Column("data_json", sa.Text(), nullable=False),
        sa.CheckConstraint("json_valid(data_json)", name="data_json"),
    )


def _create_indexes() -> None:
    op.create_index("ix_authoring_sessions_world_id", "authoring_sessions", ["world_id"])
    op.create_index("ix_authoring_messages_session_id", "authoring_messages", ["session_id"])
    op.create_index("ix_authoring_proposals_world_id", "authoring_proposals", ["world_id"])
    op.create_index("ix_authoring_proposals_session_id", "authoring_proposals", ["session_id"])


def _rename_all(suffix: str) -> None:
    for table in _TABLES:
        op.rename_table(table, f"_{table}{suffix}")


def _drop_all(suffix: str) -> None:
    for table in _TABLES:
        op.drop_table(f"_{table}{suffix}")


def upgrade() -> None:
    _rename_all("_old")
    _create_column_tables()
    op.execute(
        """
        INSERT INTO authoring_sessions (id, world_id, title, created_at, updated_at)
        SELECT id, world_id,
               COALESCE(json_extract(data_json, '$.title'), '创作对话'),
               COALESCE(json_extract(data_json, '$.created_at'), updated_at),
               updated_at
        FROM _authoring_sessions_old
        """
    )
    op.execute(
        """
        INSERT INTO authoring_proposals (
            id, world_id, session_id, status, summary, operations_json, citations_json, base_revision, revision,
            applied_operation_indexes_json, result_ids_json, created_at, resolved_at
        )
        SELECT id, world_id, session_id,
               json_extract(data_json, '$.status'),
               COALESCE(json_extract(data_json, '$.summary'), ''),
               COALESCE(json_extract(data_json, '$.operations'), '[]'),
               COALESCE(json_extract(data_json, '$.citations'), '[]'),
               json_extract(data_json, '$.base_revision'),
               COALESCE(json_extract(data_json, '$.revision'), 0),
               COALESCE(json_extract(data_json, '$.applied_operation_indexes'), '[]'),
               COALESCE(json_extract(data_json, '$.result_ids'), '[]'),
               json_extract(data_json, '$.created_at'),
               json_extract(data_json, '$.resolved_at')
        FROM _authoring_proposals_old
        """
    )
    op.execute(
        """
        INSERT INTO authoring_messages (id, session_id, role, content, proposal_id, citations_json, created_at)
        SELECT m.id, m.session_id,
               json_extract(m.data_json, '$.role'),
               COALESCE(json_extract(m.data_json, '$.content'), ''),
               (SELECT p.id FROM authoring_proposals p WHERE p.id = json_extract(m.data_json, '$.proposal_id')),
               COALESCE(json_extract(m.data_json, '$.citations'), '[]'),
               json_extract(m.data_json, '$.created_at')
        FROM _authoring_messages_old m
        """
    )
    _drop_all("_old")
    _create_indexes()


def downgrade() -> None:
    _rename_all("_new")
    _create_blob_tables()
    op.execute(
        """
        INSERT INTO authoring_sessions (id, world_id, updated_at, data_json)
        SELECT id, world_id, updated_at,
               json_object('id', id, 'world_id', world_id, 'title', title,
                           'created_at', created_at, 'updated_at', updated_at)
        FROM _authoring_sessions_new
        """
    )
    op.execute(
        """
        INSERT INTO authoring_proposals (id, world_id, session_id, data_json)
        SELECT id, world_id, session_id,
               json_object('id', id, 'world_id', world_id, 'session_id', session_id, 'status', status,
                           'summary', summary, 'operations', json(operations_json),
                           'citations', json(citations_json), 'base_revision', base_revision,
                           'created_at', created_at, 'resolved_at', resolved_at,
                           'applied_operation_indexes', json(applied_operation_indexes_json),
                           'result_ids', json(result_ids_json), 'revision', revision)
        FROM _authoring_proposals_new
        """
    )
    op.execute(
        """
        INSERT INTO authoring_messages (id, session_id, data_json)
        SELECT id, session_id,
               json_object('id', id, 'session_id', session_id, 'role', role, 'content', content,
                           'proposal_id', proposal_id, 'citations', json(citations_json), 'created_at', created_at)
        FROM _authoring_messages_new
        """
    )
    _drop_all("_new")
    _create_indexes()
