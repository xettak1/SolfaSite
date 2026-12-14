"""Songs written in the composer, beside the converted scores."""

import sqlalchemy as sa
from alembic import op

revision = "0007_compositions"
down_revision = "0006_user_sessions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("kind", sa.String(16), nullable=False, server_default="conversion"))
    op.create_table(
        "compositions",
        sa.Column(
            "project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("song_json", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("compositions")
    op.drop_column("projects", "kind")
