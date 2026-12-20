"""Named versions of a song, to compare with and go back to."""

import sqlalchemy as sa
from alembic import op

revision = "0013_song_versions"
down_revision = "0012_shared_collaboration"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "composition_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("song_json", sa.Text(), nullable=False),
        sa.Column("composer", sa.String(200), nullable=True),
        sa.Column("subtitle", sa.String(300), nullable=True),
        sa.Column("year", sa.String(20), nullable=True),
        sa.Column("dedication", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "name", name="uq_composition_version_name"),
    )
    op.create_index("ix_composition_versions_project_id", "composition_versions", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_composition_versions_project_id", table_name="composition_versions")
    op.drop_table("composition_versions")
