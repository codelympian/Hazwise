"""The ingestion pipeline: extract → clean → structure → metadata → chunk → embed → index.

`analyze()` is pure and synchronous (no DB, no network), so it's easy to test and
to run over the whole synthetic corpus. `ingest()` adds embedding and persistence.
"""

import asyncio
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.document import DocType, Document, DocumentChunk, DocumentStatus, FileType
from app.embeddings.base import EmbeddingProvider
from app.ingestion.chunker import Chunker
from app.ingestion.clean import clean_blocks
from app.ingestion.extractors import EXTRACTORS
from app.ingestion.metadata import extract_metadata
from app.ingestion.structure import build_sections
from app.ingestion.types import ChunkDraft, IngestionError

EMBED_BATCH_SIZE = 64
# Document-level fields copied onto each chunk (spec §5.2: metadata carried onto chunks).
_CARRIED_FIELDS = (
    "title",
    "document_type",
    "incident_date",
    "site",
    "category",
    "severity",
    "filename",
)


@dataclass
class AnalyzedDocument:
    title: str
    metadata: dict[str, dict[str, Any]]
    page_count: int | None
    chunks: list[ChunkDraft]


def analyze(data: bytes, file_type: FileType, filename: str, chunker: Chunker) -> AnalyzedDocument:
    extracted = EXTRACTORS[file_type](data)
    extracted.blocks = clean_blocks(extracted.blocks, extracted.page_count)
    if not extracted.blocks:
        raise IngestionError("No text content was found in the document.")

    metadata = extract_metadata(extracted, file_type, filename)
    title = str(metadata["title"]["value"])
    carried = {name: metadata[name]["value"] for name in _CARRIED_FIELDS}

    chunks = chunker.chunk(title, build_sections(extracted.blocks, title))
    for draft in chunks:
        draft.metadata = {**carried, **draft.metadata}
    if not chunks:
        raise IngestionError("The document has no text that can be indexed.")

    return AnalyzedDocument(
        title=title, metadata=metadata, page_count=extracted.page_count, chunks=chunks
    )


def _promoted(metadata: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Copy the filterable fields onto document columns (ERD §1). Only real values."""

    def value(name: str) -> Any:
        field = metadata.get(name, {})
        return field.get("value") if field.get("provenance") != "unavailable" else None

    incident_date = value("incident_date")
    severity = value("severity")
    return {
        "doc_type": value("document_type") or DocType.OTHER.value,
        "incident_date": date.fromisoformat(incident_date)
        if isinstance(incident_date, str) and len(incident_date) == 10 and incident_date[4] == "-"
        else None,
        "site": (value("site") or None) and str(value("site"))[:200],
        "category": (value("category") or None) and str(value("category"))[:100],
        "severity": severity if isinstance(severity, int) else None,
    }


async def ingest(
    session: AsyncSession,
    document: Document,
    data: bytes,
    embedder: EmbeddingProvider,
    chunker: Chunker,
) -> None:
    # CPU-heavy work runs in a thread, so the worker's event loop stays responsive.
    analyzed = await asyncio.to_thread(
        analyze, data, FileType(document.file_type), document.filename, chunker
    )
    texts = [draft.embed_text for draft in analyzed.chunks]
    vectors: list[list[float]] = []
    for start in range(0, len(texts), EMBED_BATCH_SIZE):
        vectors.extend(
            await asyncio.to_thread(
                embedder.embed_passages, texts[start : start + EMBED_BATCH_SIZE]
            )
        )

    # Reprocessing replaces the chunks wholesale, in the same transaction as the status change.
    await session.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document.id))
    for index, (draft, vector) in enumerate(zip(analyzed.chunks, vectors, strict=True)):
        session.add(
            DocumentChunk(
                org_id=document.org_id,
                document_id=document.id,
                chunk_index=index,
                header=draft.header,
                body=draft.body,
                section_path=draft.section_path,
                page_start=draft.page_start,
                page_end=draft.page_end,
                token_count=draft.token_count,
                embedding=vector,
                embedding_model=embedder.model_id,
                metadata_=draft.metadata,
            )
        )

    for column, value in _promoted(analyzed.metadata).items():
        setattr(document, column, value)
    document.title = analyzed.title[:500]
    document.metadata_ = analyzed.metadata
    document.page_count = analyzed.page_count
    document.chunk_count = len(analyzed.chunks)
    document.status = DocumentStatus.READY.value
    document.error = None
    document.processed_at = datetime.now(UTC)
    await session.commit()
