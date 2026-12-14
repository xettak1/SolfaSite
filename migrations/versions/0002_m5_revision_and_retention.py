"""M5 corrections, verification state, and project retention timestamp."""

import sqlalchemy as sa
from alembic import op

revision = "0002_m5_revision_and_retention"
down_revision = "0001_initial_api"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("last_accessed_at", sa.DateTime(timezone=True), nullable=True))
    op.execute("UPDATE projects SET last_accessed_at = created_at")
    with op.batch_alter_table("projects") as batch_op:  # SQLite can only change a column this way
        batch_op.alter_column("last_accessed_at", existing_type=sa.DateTime(timezone=True), nullable=False)
    op.create_index("ix_projects_last_accessed_at", "projects", ["last_accessed_at"])
    with op.batch_alter_table("revisions") as batch_op:
        batch_op.drop_constraint("uq_revision_interpretation", type_="unique")
        batch_op.add_column(sa.Column("parent_revision_id", sa.String(36), nullable=True))
        batch_op.create_foreign_key(
            "fk_revision_parent", "revisions", ["parent_revision_id"], ["id"], ondelete="SET NULL"
        )
        batch_op.add_column(sa.Column("patch_json", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("verified", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("revisions") as batch_op:
        batch_op.drop_column("verified")
        batch_op.drop_column("patch_json")
        batch_op.drop_constraint("fk_revision_parent", type_="foreignkey")
        batch_op.drop_column("parent_revision_id")
    with op.batch_alter_table("revisions") as batch_op:
        batch_op.create_unique_constraint(
            "uq_revision_interpretation", ["project_id", "upload_id", "tonic", "mode", "profile_id"]
        )
    op.drop_index("ix_projects_last_accessed_at", table_name="projects")
    op.drop_column("projects", "last_accessed_at")
