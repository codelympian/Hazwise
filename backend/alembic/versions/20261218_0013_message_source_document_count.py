"""messages.source_document_count: how many documents an answer's excerpts came from.

ADR-090. A nullable integer: catalogue-only, no rewrite, a brief lock. It is filled
when an answer is saved, because a later reprocess deletes the chunks it would be
counted from. There is no backfill: answers saved before this release keep null, and
their line gives only the excerpt count. Counting them now from the chunks still
present would undercount any answer whose document has since been reprocessed. The
previous app version ignores the column; the downgrade drops it.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-18 21:05:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("messages", sa.Column("source_document_count", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("messages", "source_document_count")
