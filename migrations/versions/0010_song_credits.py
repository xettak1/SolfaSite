"""Account display name, and the credits of a song: composer, subtitle, year, dedication."""

import sqlalchemy as sa
from alembic import op

revision = "0010_song_credits"
down_revision = "0009_password_resets"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("display_name", sa.String(200), nullable=True))
    op.add_column("compositions", sa.Column("composer", sa.String(200), nullable=True))
    op.add_column("compositions", sa.Column("subtitle", sa.String(300), nullable=True))
    op.add_column("compositions", sa.Column("year", sa.String(20), nullable=True))
    op.add_column("compositions", sa.Column("dedication", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("compositions", "dedication")
    op.drop_column("compositions", "year")
    op.drop_column("compositions", "subtitle")
    op.drop_column("compositions", "composer")
    op.drop_column("users", "display_name")
