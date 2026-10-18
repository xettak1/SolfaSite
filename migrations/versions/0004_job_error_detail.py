"""Expose actionable processing errors to the client."""

import sqlalchemy as sa
from alembic import op

revision = "0004_job_error_detail"
down_revision = "0003_upload_media"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("error_detail", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("jobs", "error_detail")
