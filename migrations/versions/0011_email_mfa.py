"""Optional email one-time-code sign-in verification."""

import sqlalchemy as sa
from alembic import op

revision = "0011_email_mfa"
down_revision = "0010_song_credits"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("email_verified", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column(
        "users",
        sa.Column("email_mfa_enabled", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.create_table(
        "email_mfa_challenges",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("purpose", sa.String(16), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_email_mfa_challenges_user_id", "email_mfa_challenges", ["user_id"])
    op.create_index("ix_email_mfa_challenges_expires_at", "email_mfa_challenges", ["expires_at"])


def downgrade() -> None:
    op.drop_table("email_mfa_challenges")
    op.drop_column("users", "email_mfa_enabled")
    op.drop_column("users", "email_verified")
