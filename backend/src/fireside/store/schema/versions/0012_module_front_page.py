"""Give each editable module its own title page. Frozen releases retain their original bytes."""

import json

import sqlalchemy as sa
from alembic import op
from fireside_docs.collaboration import initial_body_state
from fireside_kernel.text import normalize_name

from fireside.models.ids import new_entity_id

revision = "0012_module_front_page"
down_revision = "0011_play_harness"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    op.execute("ALTER TABLE modules ADD COLUMN front_page_id TEXT REFERENCES documents(id)")
    rows = conn.execute(
        sa.text(
            "SELECT m.id, m.world_id, m.seed, m.cover_ref, w.file_tree_json "
            "FROM modules m JOIN worlds w ON w.id=m.world_id"
        )
    ).all()
    for mid, wid, seed, cover, tree_json in rows:
        docs = conn.execute(
            sa.text("SELECT id, name, aliases_json FROM documents WHERE container_id=:wid ORDER BY name, id"),
            {"wid": wid},
        ).all()
        used = {normalize_name(label) for _, name, aliases in docs for label in (name, *json.loads(aliases))}
        name = "Title Page"
        index = 1
        while normalize_name(name) in used:
            index += 1
            name = f"Title Page {index}"
        page = new_entity_id()
        conn.execute(
            sa.text(
                "INSERT INTO documents (id, container_id, name, doc_type, aliases_json, summary, attributes_json, "
                "avatar_ref, body_markdown, body_loro) "
                "VALUES (:id, :wid, :name, 'text', '[]', '', '{}', :cover, :body, :loro)"
            ),
            {"id": page, "wid": wid, "name": name, "cover": cover, "body": seed, "loro": initial_body_state(seed)},
        )
        tree = [{"id": page, "kind": "file"}, *json.loads(tree_json)]
        listed = {node["id"] for node in tree}
        tree.extend({"id": doc_id, "kind": "file"} for doc_id, _, _ in docs if doc_id not in listed)
        conn.execute(
            sa.text("UPDATE worlds SET file_tree_json=:tree WHERE id=:wid"), {"wid": wid, "tree": json.dumps(tree)}
        )
        conn.execute(sa.text("UPDATE modules SET front_page_id=:page WHERE id=:mid"), {"page": page, "mid": mid})
    op.execute("ALTER TABLE modules DROP COLUMN cover_ref")
    with op.batch_alter_table("modules") as batch:
        batch.alter_column("front_page_id", existing_type=sa.Text(), nullable=False)
    op.execute(
        "ALTER TABLE module_versions ADD COLUMN cover_ref TEXT "
        "GENERATED ALWAYS AS (json_extract(content_json, '$.cover_ref')) VIRTUAL"
    )
    op.execute("CREATE INDEX idx_version_cover ON module_versions(cover_ref)")


def downgrade() -> None:
    raise NotImplementedError("Restore a backup to revert the module title page migration.")
