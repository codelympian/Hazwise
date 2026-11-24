"""The worker task end to end: claim → extract → chunk → embed → index → ready/failed."""

import os
import subprocess
import sys
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.roles import Role
from app.db.models import Document, DocumentChunk, User
from app.db.repositories.base import OrgContext
from app.documents.service import create_document
from app.embeddings.fastembed_provider import FastEmbedProvider
from app.seed import seed_orgs
from app.storage.local import get_storage
from app.worker.ingest import MODEL_MISSING, ingest_document
from tests.factories import SAMPLE_TXT, make_pdf


async def _new_document(session: AsyncSession, data: bytes, name: str) -> Document:
    await seed_orgs(session, get_settings().demo_password)
    admin = (
        await session.execute(select(User).where(User.email == "admin@kestrel.example"))
    ).scalar_one()
    ctx = OrgContext(admin.org_id, admin.id, Role.ADMIN)
    return await create_document(
        session, ctx, get_storage(), name, data, max_bytes=20 * 1024 * 1024
    )


async def test_ingest_makes_document_ready_with_searchable_chunks(
    session: AsyncSession, embedder: FastEmbedProvider
) -> None:
    document = await _new_document(session, SAMPLE_TXT, "nm-9001.txt")
    doc_id = document.id
    ctx: dict[str, Any] = {"embedder": embedder, "job_id": "test-job"}
    assert await ingest_document(ctx, str(doc_id)) == "ready"

    session.expire_all()
    refreshed = await session.get(Document, doc_id)
    assert refreshed is not None
    assert refreshed.status == "ready"
    assert refreshed.doc_type == "near_miss"
    assert refreshed.site == "Test Site (fictional)"
    assert str(refreshed.incident_date) == "2025-02-11"
    assert refreshed.metadata_["site"]["provenance"] == "extracted"
    assert refreshed.chunk_count >= 1

    chunk = (
        (await session.execute(select(DocumentChunk).where(DocumentChunk.document_id == doc_id)))
        .scalars()
        .first()
    )
    assert chunk is not None
    assert chunk.org_id == refreshed.org_id
    assert len(chunk.embedding) == 384
    assert chunk.embedding_model.startswith("BAAI/bge-small-en-v1.5@")
    assert chunk.metadata_["document_type"] == "near_miss"  # document metadata carried onto chunks

    # The generated tsvector column makes keyword search work with no extra step.
    hits = (
        await session.execute(
            select(func.count())
            .select_from(DocumentChunk)
            .where(
                DocumentChunk.tsv.op("@@")(func.plainto_tsquery("english", "gas detector alarm"))
            )
        )
    ).scalar_one()
    assert hits >= 1


async def test_second_job_for_same_document_is_skipped(
    session: AsyncSession, embedder: FastEmbedProvider
) -> None:
    document = await _new_document(session, SAMPLE_TXT, "a.txt")
    doc_id = document.id
    ctx: dict[str, Any] = {"embedder": embedder}
    assert await ingest_document(ctx, str(doc_id)) == "ready"
    assert await ingest_document(ctx, str(doc_id)) == "skipped"  # idempotent claim


async def test_reprocess_replaces_chunks_instead_of_duplicating(
    session: AsyncSession, embedder: FastEmbedProvider
) -> None:
    document = await _new_document(session, SAMPLE_TXT, "a.txt")
    doc_id = document.id
    ctx: dict[str, Any] = {"embedder": embedder}
    await ingest_document(ctx, str(doc_id))
    first = (await session.execute(select(func.count()).select_from(DocumentChunk))).scalar_one()
    await session.execute(text("UPDATE documents SET status = 'uploaded'"))
    await session.commit()
    await ingest_document(ctx, str(doc_id))
    second = (await session.execute(select(func.count()).select_from(DocumentChunk))).scalar_one()
    assert first == second


async def test_scanned_pdf_fails_with_a_readable_reason(
    session: AsyncSession, embedder: FastEmbedProvider
) -> None:
    # A PDF page with no text layer (what a scanned document looks like to us).
    document = await _new_document(session, make_pdf([[]]), "scan.pdf")
    doc_id = document.id
    assert await ingest_document({"embedder": embedder}, str(doc_id)) == "failed"
    session.expire_all()
    refreshed = await session.get(Document, doc_id)
    assert refreshed is not None
    assert refreshed.status == "failed"
    assert refreshed.error is not None and "OCR" in refreshed.error


async def test_missing_model_fails_documents_with_instructions(session: AsyncSession) -> None:
    document = await _new_document(session, SAMPLE_TXT, "a.txt")
    doc_id = document.id
    assert await ingest_document({"embedder": None}, str(doc_id)) == "failed"
    session.expire_all()
    refreshed = await session.get(Document, doc_id)
    assert refreshed is not None and refreshed.error == MODEL_MISSING


def test_embedding_model_loads_fully_offline() -> None:
    """Spec §5.1: after `make download-models`, the app must work with no network."""
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
    script = (
        "from app.config import get_settings;"
        "from app.embeddings.fastembed_provider import FastEmbedProvider;"
        "p = FastEmbedProvider(get_settings());"
        "print(len(p.embed_query('lockout tagout')))"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    assert result.stdout.strip().endswith("384")
