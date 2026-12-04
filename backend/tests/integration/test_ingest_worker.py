"""The worker task end to end: claim → extract → chunk → embed → index → ready/failed."""

import os
import subprocess
import sys
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.roles import Role
from app.db.models import Document, DocumentChunk, User
from app.db.repositories.base import OrgContext
from app.documents.service import create_document
from app.embeddings.fastembed_provider import FastEmbedProvider
from app.seed import seed_orgs
from app.storage.local import get_storage
from app.worker.ingest import MODEL_MISSING, ingest_document, recover_stale_documents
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


# ---------------------------------------------------------------- stale-job recovery (ADR-033)


async def _set_processing(
    session: AsyncSession, doc_id: uuid.UUID, started_ago_s: int | None
) -> None:
    started = None if started_ago_s is None else func.now() - timedelta(seconds=started_ago_s)
    await session.execute(
        update(Document)
        .where(Document.id == doc_id)
        .values(status="processing", processing_started_at=started)
    )
    await session.commit()


async def test_claim_takes_over_a_stale_processing_document(
    session: AsyncSession, embedder: FastEmbedProvider
) -> None:
    document = await _new_document(session, SAMPLE_TXT, "stale.txt")
    doc_id = document.id
    await _set_processing(session, doc_id, get_settings().ingest_job_timeout_s + 60)
    assert await ingest_document({"embedder": embedder}, str(doc_id)) == "ready"


async def test_claim_leaves_a_fresh_processing_document_alone(
    session: AsyncSession, embedder: FastEmbedProvider
) -> None:
    document = await _new_document(session, SAMPLE_TXT, "fresh.txt")
    doc_id = document.id
    await _set_processing(session, doc_id, 5)  # a live job claimed it 5 s ago
    assert await ingest_document({"embedder": embedder}, str(doc_id)) == "skipped"


class _RecordingRedis:
    def __init__(self) -> None:
        self.jobs: list[tuple[str, ...]] = []

    async def enqueue_job(self, name: str, *args: str) -> None:
        self.jobs.append((name, *args))


async def test_recovery_sweep_requeues_only_stale_documents(session: AsyncSession) -> None:
    stale = await _new_document(session, SAMPLE_TXT, "s.txt")
    stale_id = stale.id
    fresh = await create_document(
        session,
        OrgContext(stale.org_id, stale.uploaded_by or uuid.uuid4(), Role.ADMIN),
        get_storage(),
        "f.txt",
        b"Fresh content that is a different file.\n",
        max_bytes=20 * 1024 * 1024,
    )
    fresh_id = fresh.id
    await _set_processing(session, stale_id, None)  # NULL start time counts as stale
    await _set_processing(session, fresh_id, 5)
    redis = _RecordingRedis()
    assert await recover_stale_documents({"redis": redis}) == 1
    assert redis.jobs == [("ingest_document", str(stale_id))]


async def test_reembed_condition_skips_live_jobs_but_includes_stale(session: AsyncSession) -> None:
    from app.db.models.document import reprocessable

    live = await _new_document(session, SAMPLE_TXT, "live.txt")
    live_id = live.id
    await _set_processing(session, live_id, 5)
    timeout = get_settings().ingest_job_timeout_s
    matched = (
        (await session.execute(select(Document.id).where(reprocessable(timeout)))).scalars().all()
    )
    assert live_id not in matched
    await _set_processing(session, live_id, timeout + 60)
    matched = (
        (await session.execute(select(Document.id).where(reprocessable(timeout)))).scalars().all()
    )
    assert live_id in matched
