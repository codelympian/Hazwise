"""chunk_windows: short embedded windows of each chunk, for search (ADR-093).

One new table, plus a unique (id, org_id) on document_chunks so Postgres can enforce that a
window belongs to its chunk's organization. Adding that constraint blocks reads and writes
of document_chunks until the migration commits, so also during the copy and the vector index
build below: about a second at the current size (712 chunks). With a table too large for
that, build the unique index CONCURRENTLY first and copy the rows in a separate step.

The INSERT gives every existing chunk one starter window, a copy of its own text and vector
marked version 0, so search finds old documents at once, as well as it did before. It
computes nothing, only touches the new table, and runs before the vector index is built.
`make embed-windows` replaces the starters with real windows afterwards; that is slow, so
it isn't part of the migration.

Rollback: the previous app version ignores the table, and the downgrade drops it. Nothing
is lost, since windows are computed from the chunks. A worker still running the previous
version would store chunks without windows; `make embed-windows` finds those too.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-22 14:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_unique_constraint("uq_document_chunks_id_org_id", "document_chunks", ["id", "org_id"])
    op.create_table(
        "chunk_windows",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("chunk_id", sa.Uuid(), nullable=False),
        sa.Column("window_index", sa.Integer(), nullable=False),
        sa.Column("version", sa.SmallInteger(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(384), nullable=False),
        sa.Column("embedding_model", sa.String(200), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name="fk_chunk_windows_org_id_organizations",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["chunk_id", "org_id"],
            ["document_chunks.id", "document_chunks.org_id"],
            name="fk_chunk_windows_chunk_same_org",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_chunk_windows"),
        # Also the index for the foreign key to document_chunks.
        sa.UniqueConstraint("chunk_id", "window_index", name="uq_chunk_windows_chunk_index"),
    )
    op.execute(
        """
        INSERT INTO chunk_windows
            (id, org_id, chunk_id, window_index, version, text, embedding, embedding_model)
        SELECT gen_random_uuid(), org_id, id, 0, 0, header || E'\\n' || body, embedding,
               embedding_model
        FROM document_chunks
        """
    )
    op.create_index("ix_chunk_windows_org_id", "chunk_windows", ["org_id"])
    op.create_index(
        "ix_chunk_windows_embedding_hnsw",
        "chunk_windows",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


def downgrade() -> None:
    op.drop_table("chunk_windows")  # drops its indexes too
    op.drop_constraint("uq_document_chunks_id_org_id", "document_chunks", type_="unique")
