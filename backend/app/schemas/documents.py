import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.db.models.document import DocType, DocumentStatus, FileType

Provenance = Literal["extracted", "inferred", "unavailable"]


class MetadataFieldOut(BaseModel):
    value: Any = None
    provenance: Provenance
    evidence: str | None = None
    note: str | None = None
    conflict: list[int] | None = None


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    filename: str
    title: str | None
    file_type: FileType
    doc_type: DocType
    status: DocumentStatus
    error: str | None
    size_bytes: int
    page_count: int | None
    chunk_count: int | None = Field(description="Null without technical details (ADR-090)")
    site: str | None
    incident_date: date | None
    category: str | None
    severity: int | None
    is_synthetic: bool
    created_at: datetime
    processed_at: datetime | None


class DocumentDetailOut(DocumentOut):
    metadata: dict[str, MetadataFieldOut] = Field(validation_alias="metadata_")
    extraction_note: str | None = Field(
        default=None,
        description="Why the latest incident extraction created no incident; null otherwise.",
    )
    can_reprocess: bool = Field(
        default=False, description="Whether you may reprocess it: admins and its uploader"
    )


class DocumentListOut(BaseModel):
    items: list[DocumentOut]
    total: int


class ChunkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    chunk_index: int
    header: str
    body: str
    section_path: str
    page_start: int | None
    page_end: int | None
    token_count: int | None = Field(description="Null without technical details (ADR-090)")


class ChunkListOut(BaseModel):
    items: list[ChunkOut]
    total: int
