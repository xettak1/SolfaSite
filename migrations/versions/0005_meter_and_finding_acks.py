"""Meter override on revisions and acknowledged (resolved) findings."""

import sqlalchemy as sa
from alembic import op

revision = "0005_meter_and_finding_acks"
down_revision = "0004_job_error_detail"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("revisions", sa.Column("time_signature", sa.String(10), nullable=True))
    op.create_table(
        "finding_acks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "project_id",
            sa.String(36),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("finding_key", sa.String(64), nullable=False),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("project_id", "finding_key", name="uq_ack_project_key"),
    )
    op.create_index("ix_finding_acks_project_id", "finding_acks", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_finding_acks_project_id", table_name="finding_acks")
    op.drop_table("finding_acks")
    op.drop_column("revisions", "time_signature")
