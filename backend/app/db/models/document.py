import uuid
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ColumnElement,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    and_,
    func,
    or_,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, OrgOwnedMixin, TimestampMixin, UUIDPrimaryKeyMixin

# Fixed by the schema (ADR-021). Changing the model means a migration plus `make reembed`.
EMBEDDING_DIM = 384


class DocumentStatus(StrEnum):
    UPLOADED = "uploaded"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class FileType(StrEnum):
    PDF = "pdf"
    DOCX = "docx"
    TXT = "txt"
    CSV = "csv"


class DocType(StrEnum):
    INCIDENT_REPORT = "incident_report"
    NEAR_MISS = "near_miss"
    PROCEDURE = "procedure"
    PERMIT = "permit"
    JSA = "jsa"
    CORRECTIVE_ACTION_LOG = "corrective_action_log"
    INCIDENT_LOG = "incident_log"
    OTHER = "other"


def _in(values: type[StrEnum]) -> str:
    return ", ".join(f"'{v.value}'" for v in values)


def stale_processing(timeout_s: int) -> ColumnElement[bool]:
    """A `processing` document whose job is presumed dead. NULL counts as stale, so rows
    from before the column existed can never stay stuck."""
    return and_(
        Document.status == DocumentStatus.PROCESSING.value,
        or_(
            Document.processing_started_at.is_(None),
            Document.processing_started_at < func.now() - timedelta(seconds=timeout_s),
        ),
    )


def reprocessable(timeout_s: int) -> ColumnElement[bool]:
    """Reprocess and reembed may restart a document only if it's finished or stale."""
    return or_(
        Document.status.in_((DocumentStatus.READY.value, DocumentStatus.FAILED.value)),
        stale_processing(timeout_s),
    )


class Document(UUIDPrimaryKeyMixin, OrgOwnedMixin, TimestampMixin, Base):
    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(f"status IN ({_in(DocumentStatus)})", name="status_valid"),
        CheckConstraint(f"file_type IN ({_in(FileType)})", name="file_type_valid"),
        CheckConstraint(f"doc_type IN ({_in(DocType)})", name="doc_type_valid"),
        CheckConstraint("severity BETWEEN 1 AND 5", name="severity_range"),
        UniqueConstraint("org_id", "sha256", name="uq_documents_org_id_sha256"),
        # Target of the chunks' composite FK: lets the DB enforce same-tenant chunks.
        UniqueConstraint("id", "org_id", name="uq_documents_id_org_id"),
        Index("ix_documents_org_id_status", "org_id", "status"),
        Index("ix_documents_org_id_doc_type", "org_id", "doc_type"),
    )

    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    file_type: Mapped[str] = mapped_column(String(10), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=DocumentStatus.UPLOADED)
    error: Mapped[str | None] = mapped_column(Text)

    title: Mapped[str | None] = mapped_column(String(500))
    doc_type: Mapped[str] = mapped_column(String(40), nullable=False, default=DocType.OTHER)
    # Promoted from metadata for SQL filters (ERD §1). metadata stays the source of truth.
    incident_date: Mapped[date | None] = mapped_column(Date)
    site: Mapped[str | None] = mapped_column(String(200))
    category: Mapped[str | None] = mapped_column(String(100))
    severity: Mapped[int | None] = mapped_column(SmallInteger)
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )

    page_count: Mapped[int | None] = mapped_column(Integer)
    chunk_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set when a worker claims the document. Lets stuck `processing` rows be detected (ADR-033).
    processing_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    chunks: Mapped[list["DocumentChunk"]] = relationship(
        back_populates="document", cascade="all, delete-orphan", passive_deletes=True
    )


class DocumentChunk(UUIDPrimaryKeyMixin, OrgOwnedMixin, TimestampMixin, Base):
    __tablename__ = "document_chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index", name="uq_document_chunks_document_index"),
        # Lets a window's foreign key include the org.
        UniqueConstraint("id", "org_id", name="uq_document_chunks_id_org_id"),
        # A chunk must belong to the same org as its document, enforced by Postgres.
        ForeignKeyConstraint(
            ["document_id", "org_id"],
            ["documents.id", "documents.org_id"],
            name="fk_document_chunks_document_same_org",
            ondelete="CASCADE",
        ),
        CheckConstraint("token_count > 0", name="token_count_positive"),
        Index(
            "ix_document_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_document_chunks_tsv", "tsv", postgresql_using="gin"),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(index=True, nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    header: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    section_path: Mapped[str] = mapped_column(Text, nullable=False, default="")
    page_start: Mapped[int | None] = mapped_column(Integer)
    page_end: Mapped[int | None] = mapped_column(Integer)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM), nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(200), nullable=False)
    # Generated by Postgres, so keyword search can never drift from the text.
    tsv: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('english', header || ' ' || body)", persisted=True),
    )
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )

    document: Mapped[Document] = relationship(back_populates="chunks")


class ChunkWindow(UUIDPrimaryKeyMixin, OrgOwnedMixin, TimestampMixin, Base):
    """A short piece of a chunk with its own vector, used to find and rerank the chunk
    (ADR-093). Every chunk has at least one."""

    __tablename__ = "chunk_windows"
    __table_args__ = (
        # Its index also serves the foreign key below.
        UniqueConstraint("chunk_id", "window_index", name="uq_chunk_windows_chunk_index"),
        # A window must belong to the same org as its chunk, enforced by Postgres.
        ForeignKeyConstraint(
            ["chunk_id", "org_id"],
            ["document_chunks.id", "document_chunks.org_id"],
            name="fk_chunk_windows_chunk_same_org",
            ondelete="CASCADE",
        ),
        Index(
            "ix_chunk_windows_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    chunk_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    window_index: Mapped[int] = mapped_column(Integer, nullable=False)
    # Which splitter made it (app/ingestion/windows.py); 0 = copied whole by migration 0014.
    version: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)  # exactly what was embedded
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM), nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(200), nullable=False)
