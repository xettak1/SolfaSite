"""What kind of sheet an upload is, and the library of scores people share."""

import sqlalchemy as sa
from alembic import op

revision = "0008_shared_scores"
down_revision = "0007_compositions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("uploads", sa.Column("notation", sa.String(8), nullable=True))
    op.create_table(
        "shared_scores",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="SET NULL"), nullable=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("composer", sa.Text(), nullable=True),
        sa.Column("subtitle", sa.Text(), nullable=True),
        sa.Column("doh", sa.String(40), nullable=True),
        sa.Column("meter", sa.String(10), nullable=True),
        sa.Column("bars", sa.Integer(), nullable=False),
        sa.Column("profile_id", sa.String(80), nullable=False),
        sa.Column("score_json", sa.Text(), nullable=False),
        sa.Column("conversion_json", sa.Text(), nullable=False),
        sa.Column("downloads", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", name="uq_shared_scores_project"),
    )
    op.create_index("ix_shared_scores_owner_id", "shared_scores", ["owner_id"])
    op.create_index("ix_shared_scores_updated_at", "shared_scores", ["updated_at"])


def downgrade() -> None:
    op.drop_table("shared_scores")
    op.drop_column("uploads", "notation")
