"""Versioned shared-score collaboration requests."""

import sqlalchemy as sa
from alembic import op

revision = "0012_shared_collaboration"
down_revision = "0011_email_mfa"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "shared_scores",
        sa.Column("current_version", sa.Integer(), server_default="1", nullable=False),
    )
    op.create_table(
        "shared_score_edit_requests",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "shared_score_id", sa.String(36), sa.ForeignKey("shared_scores.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("requester_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("shared_score_id", "requester_id", name="uq_shared_edit_requester"),
    )
    op.create_index("ix_shared_score_edit_requests_shared_score_id", "shared_score_edit_requests", ["shared_score_id"])
    op.create_index("ix_shared_score_edit_requests_requester_id", "shared_score_edit_requests", ["requester_id"])
    op.create_table(
        "shared_score_workspaces",
        sa.Column(
            "shared_score_id", sa.String(36), sa.ForeignKey("shared_scores.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column(
            "project_id", sa.String(36), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, unique=True
        ),
        sa.Column("base_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_shared_score_workspaces_project_id", "shared_score_workspaces", ["project_id"])
    op.create_table(
        "shared_score_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "shared_score_id", sa.String(36), sa.ForeignKey("shared_scores.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("base_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("submitted_by", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column(
            "request_id",
            sa.String(36),
            sa.ForeignKey("shared_score_edit_requests.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("composer", sa.Text(), nullable=True),
        sa.Column("subtitle", sa.Text(), nullable=True),
        sa.Column("doh", sa.String(40), nullable=True),
        sa.Column("meter", sa.String(10), nullable=True),
        sa.Column("bars", sa.Integer(), nullable=False),
        sa.Column("tonic", sa.String(2), nullable=False),
        sa.Column("mode", sa.String(12), nullable=False),
        sa.Column("profile_id", sa.String(80), nullable=False),
        sa.Column("score_json", sa.Text(), nullable=False),
        sa.Column("conversion_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("shared_score_id", "version_number", name="uq_shared_score_version"),
    )
    op.create_index("ix_shared_score_versions_shared_score_id", "shared_score_versions", ["shared_score_id"])


def downgrade() -> None:
    op.drop_index("ix_shared_score_versions_shared_score_id", table_name="shared_score_versions")
    op.drop_table("shared_score_versions")
    op.drop_index("ix_shared_score_workspaces_project_id", table_name="shared_score_workspaces")
    op.drop_table("shared_score_workspaces")
    op.drop_index("ix_shared_score_edit_requests_requester_id", table_name="shared_score_edit_requests")
    op.drop_index("ix_shared_score_edit_requests_shared_score_id", table_name="shared_score_edit_requests")
    op.drop_table("shared_score_edit_requests")
    op.drop_column("shared_scores", "current_version")
