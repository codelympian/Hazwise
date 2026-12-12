"""job_assessments.timezone: the zone an assessment's times were planned in.

Phase 9 (ADR-070). One column with a constant default. On Postgres 11 and later that is
a catalogue-only change: no table rewrite, and only a brief lock. Existing rows get
'UTC', which is how their times were already shown, so nothing changes for them and
there's nothing to backfill. The previous app version ignores the column. The downgrade
drops it, losing only the zones of assessments made since.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-10 21:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "job_assessments",
        sa.Column("timezone", sa.String(length=64), server_default="UTC", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("job_assessments", "timezone")
