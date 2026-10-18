"""Store validated upload page count for source review."""

import sqlalchemy as sa
from alembic import op

revision = "0003_upload_media"
down_revision = "0002_m5_revision_and_retention"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("uploads", sa.Column("page_count", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("uploads", "page_count")
