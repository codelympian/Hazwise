"""messages.neighbour_chunk_ids: which chunks were merged into each source of an answer.

ADR-078. The retriever now adds the chunk after each of the top few results to that
source (RETRIEVAL_NEIGHBOURS). The message keeps a map from each primary chunk id to
the neighbour ids merged into it, so the sources endpoint can rebuild exactly what the
model was shown.

One JSONB column with a constant default. On Postgres 11 and later that is a
catalogue-only change: no table rewrite, and only a brief lock. Existing messages get
'{}', which is what they were: answers with no neighbours merged in, so their sources
rebuild as before and there's nothing to backfill. The previous app version ignores the
column. The downgrade drops it; reloaded sources of newer answers then show the primary
chunk alone, without the merged neighbour text.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-16 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "messages",
        sa.Column(
            "neighbour_chunk_ids",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("messages", "neighbour_chunk_ids")
