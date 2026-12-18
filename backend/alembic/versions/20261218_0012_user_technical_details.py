"""users.show_technical_details: the "Show technical details" preference (ADR-090).

One boolean column with a constant default. On Postgres 11 and later that is a
catalogue-only change: no table rewrite, and only a brief lock. Existing users get
false, which is the default for everyone; `make seed` turns it on for the demo
accounts. The previous app version ignores the column. The downgrade drops it, and
non-admins then lose the technical details they had turned on.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-18 21:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "show_technical_details",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "show_technical_details")
