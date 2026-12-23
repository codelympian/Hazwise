"""Give existing documents their search windows: `make embed-windows` (ADR-093).

Uploads get windows during ingestion. Documents from before migration 0014 have one starter
window per chunk, which searches no better than before. This replaces them, one document at
a time, without touching the chunks, so saved citations keep working. It's safe to stop and
run again: finished documents are skipped. Run it too after WINDOW_VERSION changes.

It embeds in this process, on the CPU, at roughly 4 windows a second on a laptop: a
200-page report takes several minutes. An operator task across all organizations.
"""

import asyncio
import uuid

from sqlalchemy import ColumnElement, delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import ChunkWindow, Document, DocumentChunk
from app.db.models.document import DocumentStatus
from app.db.session import get_engine, get_sessionmaker
from app.embeddings.base import EmbeddingProvider
from app.embeddings.fastembed_provider import get_embedding_provider
from app.ingestion.pipeline import build_windows
from app.ingestion.windows import WINDOW_VERSION
from app.logging_config import configure_logging, get_logger

_log = get_logger("app.embed_windows")


async def embed_missing_windows(
    session: AsyncSession, embedder: EmbeddingProvider, org_id: uuid.UUID | None = None
) -> int:
    """Rebuild the windows of ready documents that lack current ones. Returns how many."""
    current = exists().where(
        ChunkWindow.chunk_id == DocumentChunk.id,
        ChunkWindow.version == WINDOW_VERSION,
        ChunkWindow.embedding_model == embedder.model_id,
    )
    wanted: list[ColumnElement[bool]] = [
        Document.status == DocumentStatus.READY.value,
        exists().where(DocumentChunk.document_id == Document.id, ~current),
    ]
    if org_id is not None:
        wanted.append(Document.org_id == org_id)
    documents = (
        await session.execute(
            select(Document.id, Document.org_id, Document.filename)
            .where(*wanted)
            .order_by(Document.chunk_count, Document.id)  # short ones first
        )
    ).all()
    done = 0
    for document in documents:
        rows = await session.execute(
            select(DocumentChunk.id, DocumentChunk.header, DocumentChunk.body)
            .where(DocumentChunk.document_id == document.id)
            .order_by(DocumentChunk.chunk_index)
        )
        chunks = [(r.id, r.header, r.body) for r in rows]
        await session.commit()  # no open transaction during the slow part
        windows = await build_windows(document.org_id, document.filename, chunks, embedder)
        chunk_ids = [c[0] for c in chunks]
        # Lock the chunks before their windows, as reprocessing and deleting do, so neither
        # can deadlock with this, and a second copy of this command waits its turn.
        locked = await session.execute(
            select(DocumentChunk.id)
            .where(DocumentChunk.id.in_(chunk_ids))
            .order_by(DocumentChunk.id)
            .with_for_update(key_share=True)
        )
        if not chunk_ids or len(locked.all()) != len(chunk_ids):
            # Reprocessed or deleted meanwhile: these chunks are gone, and new ones have windows.
            await session.rollback()
            _log.info("windows_skipped", document_id=str(document.id))
            continue
        await session.execute(delete(ChunkWindow).where(ChunkWindow.chunk_id.in_(chunk_ids)))
        session.add_all(windows)
        await session.commit()
        done += 1
        _log.info(
            "windows_embedded",
            document_id=str(document.id),
            windows=len(windows),
            done=done,
            total=len(documents),
        )
    return done


async def main() -> None:
    configure_logging(get_settings().log_level, json=False)
    embedder = await asyncio.to_thread(get_embedding_provider)
    async with get_sessionmaker()() as session:
        done = await embed_missing_windows(session, embedder)
    await get_engine().dispose()
    _log.info("windows_done", documents=done)


if __name__ == "__main__":
    asyncio.run(main())
