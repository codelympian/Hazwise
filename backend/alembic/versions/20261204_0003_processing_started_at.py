"""documents.processing_started_at, for stale-job recovery (ADR-033).

A document whose worker died stays in `processing` forever without this. With
it, a `processing` row older than the job timeout counts as stale and can be
taken over. Existing rows get NULL, which also counts as stale.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("documents", sa.Column("processing_started_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("documents", "processing_started_at")
