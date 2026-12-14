"""users.session_version: ends a user's other sessions when their password changes.

ADR-073. One integer column with a constant default. On Postgres 11 and later that is
a catalogue-only change: no table rewrite, and only a brief lock. Existing rows get 0,
the version that sessions issued before this release decode to, so nobody is signed
out by the deploy and there's nothing to backfill. The previous app version ignores
the column. The downgrade drops it; sessions then stop being checked against it.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-14 16:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("session_version", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("users", "session_version")
