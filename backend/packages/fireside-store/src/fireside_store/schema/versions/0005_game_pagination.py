"""Index recent games and the latest active game for bounded lobby reads."""

from alembic import op

revision = "0005_game_pagination"
down_revision = "0004_folder_scoped_names"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("idx_games_recent", "games", ["updated_at", "id"])
    op.create_index("idx_games_status_recent", "games", ["status", "updated_at", "id"])


def downgrade() -> None:
    op.drop_index("idx_games_status_recent", table_name="games")
    op.drop_index("idx_games_recent", table_name="games")
