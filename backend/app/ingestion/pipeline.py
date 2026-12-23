"""The ingestion pipeline: extract → clean → structure → metadata → chunk → embed → index.

`analyze()` is pure and synchronous (no DB, no network), so it's easy to test and
to run over the whole synthetic corpus. `ingest()` adds embedding and persistence.
"""

import asyncio
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.document import (
    ChunkWindow,
    DocType,
    Document,
    DocumentChunk,
    DocumentStatus,
    FileType,
)
from app.embeddings.base import EmbeddingProvider
from app.ingestion.chunker import Chunker
from app.ingestion.clean import clean_blocks
from app.ingestion.extractors import EXTRACTORS
from app.ingestion.metadata import extract_metadata
from app.ingestion.structure import build_sections
from app.ingestion.types import ChunkDraft, IngestionError
from app.ingestion.windows import WINDOW_VERSION, chunk_windows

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


async def embed_texts(embedder: EmbeddingProvider, texts: list[str]) -> list[list[float]]:
    """Embed in batches, off the event loop. Batches hold texts of similar length, because
    every text in a batch is padded to the longest one."""
    order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
    vectors: list[list[float]] = [[] for _ in texts]
    for start in range(0, len(order), EMBED_BATCH_SIZE):
        batch = order[start : start + EMBED_BATCH_SIZE]
        embedded = await asyncio.to_thread(embedder.embed_passages, [texts[i] for i in batch])
        for i, vector in zip(batch, embedded, strict=True):
            vectors[i] = vector
    return vectors


async def build_windows(
    org_id: uuid.UUID,
    filename: str,
    chunks: Sequence[tuple[uuid.UUID, str, str]],
    embedder: EmbeddingProvider,
) -> list[ChunkWindow]:
    """The windows (ADR-093) of `chunks`, given as (id, header, body), ready to be saved."""
    pieces = [
        (chunk_id, index, text)
        for chunk_id, header, body in chunks
        for index, text in enumerate(chunk_windows(filename, header, body))
    ]
    vectors = await embed_texts(embedder, [text for _, _, text in pieces])
    return [
        ChunkWindow(
            org_id=org_id,
            chunk_id=chunk_id,
            window_index=index,
            version=WINDOW_VERSION,
            text=text,
            embedding=vector,
            embedding_model=embedder.model_id,
        )
        for (chunk_id, index, text), vector in zip(pieces, vectors, strict=True)
    ]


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
    vectors = await embed_texts(embedder, [draft.embed_text for draft in analyzed.chunks])
    chunk_ids = [uuid.uuid4() for _ in analyzed.chunks]
    windows = await build_windows(
        document.org_id,
        document.filename,
        [(i, d.header, d.body) for i, d in zip(chunk_ids, analyzed.chunks, strict=True)],
        embedder,
    )

    # Reprocessing replaces the chunks wholesale, in the same transaction as the status change.
    await session.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document.id))
    for index, (chunk_id, draft, vector) in enumerate(
        zip(chunk_ids, analyzed.chunks, vectors, strict=True)
    ):
        session.add(
            DocumentChunk(
                id=chunk_id,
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
    await session.flush()  # the chunks first: windows refer to them
    session.add_all(windows)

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
