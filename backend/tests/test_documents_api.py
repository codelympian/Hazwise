import uuid
from datetime import timedelta

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.roles import Role
from app.db.models import Document, User
from app.db.repositories.base import OrgContext
from app.embeddings.fastembed_provider import FastEmbedProvider
from app.ingestion.pipeline import ingest
from app.seed import seed_orgs
from app.storage.local import get_storage
from app.worker.ingest import chunker_from_settings
from tests.conftest import FakeQueue, login, register
from tests.factories import SAMPLE_TXT, make_pdf


async def _upload(
    client: AsyncClient, csrf: str, name: str, data: bytes, content_type: str = "text/plain"
) -> Response:
    return await client.post(
        "/documents", headers={"X-CSRF-Token": csrf}, files={"file": (name, data, content_type)}
    )


async def test_upload_stores_file_and_queues_processing(
    client: AsyncClient, queue: FakeQueue, session: AsyncSession
) -> None:
    csrf = await register(client, "up@example.com")
    response = await _upload(client, csrf, "nm-9001.txt", SAMPLE_TXT)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "uploaded"
    assert body["file_type"] == "txt"
    assert queue.ingest_jobs == [uuid.UUID(body["id"])]

    document = (await session.execute(select(Document))).scalar_one()
    assert get_storage().get(document.storage_key) == SAMPLE_TXT
    assert "nm-9001" not in document.storage_key  # generated key, not the user's filename


async def test_upload_requires_csrf_token(client: AsyncClient) -> None:
    await register(client, "nocsrf@example.com")
    response = await client.post("/documents", files={"file": ("a.txt", SAMPLE_TXT, "text/plain")})
    assert response.status_code == 403


async def test_invalid_file_is_rejected_with_reason_and_not_stored(
    client: AsyncClient, queue: FakeQueue
) -> None:
    csrf = await register(client, "bad@example.com")
    response = await _upload(client, csrf, "evil.pdf", b"MZ\x90\x00 not a pdf", "application/pdf")
    assert response.status_code == 422
    assert "doesn't match" in response.json()["detail"]
    assert queue.ingest_jobs == []
    assert (await client.get("/documents")).json()["total"] == 0


async def test_duplicate_upload_is_a_clear_conflict(client: AsyncClient) -> None:
    csrf = await register(client, "dup-doc@example.com")
    assert (await _upload(client, csrf, "a.txt", SAMPLE_TXT)).status_code == 201
    second = await _upload(client, csrf, "renamed-copy.txt", SAMPLE_TXT)
    assert second.status_code == 409


async def test_oversized_upload_is_413(client: AsyncClient) -> None:
    csrf = await register(client, "big@example.com")
    limit = get_settings().max_upload_mb * 1024 * 1024
    response = await _upload(client, csrf, "big.txt", b"a" * (limit + 1))
    assert response.status_code == 413


async def test_list_filters_and_search(client: AsyncClient) -> None:
    csrf = await register(client, "list@example.com")
    await _upload(client, csrf, "nm-9001.txt", SAMPLE_TXT)
    await _upload(client, csrf, "notes.txt", b"Unrelated text about scaffolds.\n")
    assert (await client.get("/documents")).json()["total"] == 2
    assert (await client.get("/documents", params={"q": "nm-9001"})).json()["total"] == 1
    assert (await client.get("/documents", params={"status": "ready"})).json()["total"] == 0
    assert (await client.get("/documents", params={"status": "nonsense"})).status_code == 422


async def _set_state(
    session: AsyncSession, doc_id: str, status: str, started: object = None
) -> None:
    await session.execute(
        update(Document)
        .where(Document.id == uuid.UUID(doc_id))
        .values(status=status, processing_started_at=started)
    )
    await session.commit()


@pytest.mark.parametrize("status", ["ready", "failed"])
async def test_reprocess_requeues_a_finished_document(
    client: AsyncClient, queue: FakeQueue, session: AsyncSession, status: str
) -> None:
    csrf = await register(client, f"re-{status}@example.com")
    doc_id = (await _upload(client, csrf, "a.txt", SAMPLE_TXT)).json()["id"]
    await _set_state(session, doc_id, status)
    response = await client.post(f"/documents/{doc_id}/reprocess", headers={"X-CSRF-Token": csrf})
    assert response.status_code == 200
    assert response.json()["status"] == "uploaded"
    assert len(queue.ingest_jobs) == 2


@pytest.mark.parametrize(
    ("status", "started_ago_s"),
    [("uploaded", None), ("processing", 5)],  # queued, or processing within the job timeout
)
async def test_reprocess_refuses_a_document_a_live_job_holds(
    client: AsyncClient,
    queue: FakeQueue,
    session: AsyncSession,
    status: str,
    started_ago_s: int | None,
) -> None:
    csrf = await register(client, f"busy-{status}@example.com")
    doc_id = (await _upload(client, csrf, "a.txt", SAMPLE_TXT)).json()["id"]
    if started_ago_s is not None:
        await _set_state(session, doc_id, status, func.now() - timedelta(seconds=started_ago_s))
    response = await client.post(f"/documents/{doc_id}/reprocess", headers={"X-CSRF-Token": csrf})
    assert response.status_code == 409
    assert status in response.json()["detail"]
    assert len(queue.ingest_jobs) == 1  # only the original upload job


@pytest.mark.parametrize("started", ["stale", "missing"])
async def test_reprocess_rescues_a_stale_processing_document(
    client: AsyncClient, queue: FakeQueue, session: AsyncSession, started: str
) -> None:
    """A worker that died leaves `processing` behind. Past the job timeout (or with no
    start time at all, as for rows from before the column existed) it can be reprocessed."""
    csrf = await register(client, f"stale-{started}@example.com")
    doc_id = (await _upload(client, csrf, "a.txt", SAMPLE_TXT)).json()["id"]
    timeout = get_settings().ingest_job_timeout_s
    when = func.now() - timedelta(seconds=timeout + 60) if started == "stale" else None
    await _set_state(session, doc_id, "processing", when)
    response = await client.post(f"/documents/{doc_id}/reprocess", headers={"X-CSRF-Token": csrf})
    assert response.status_code == 200
    assert len(queue.ingest_jobs) == 2


async def test_file_download_is_sandboxed(client: AsyncClient) -> None:
    csrf = await register(client, "dl@example.com")
    doc_id = (
        await _upload(
            client, csrf, "report.pdf", make_pdf([[("Hello", 11, False)]]), "application/pdf"
        )
    ).json()["id"]
    response = await client.get(f"/documents/{doc_id}/file")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-security-policy"] == "sandbox"
    assert response.headers["x-content-type-options"] == "nosniff"


async def test_documents_and_chunks_are_isolated_between_orgs(
    client: AsyncClient, session: AsyncSession, embedder: FastEmbedProvider
) -> None:
    """Org B can't list, read, download, reprocess or see the chunks of org A's documents."""
    password = get_settings().demo_password
    await seed_orgs(session, password)
    csrf_a = await login(client, "admin@kestrel.example", password)
    doc_id = (await _upload(client, csrf_a, "nm-9001.txt", SAMPLE_TXT)).json()["id"]

    # Process it for real, so org A has chunks in the database.
    admin_a = (
        await session.execute(select(User).where(User.email == "admin@kestrel.example"))
    ).scalar_one()
    document = await session.get(Document, uuid.UUID(doc_id))
    assert document is not None
    await ingest(session, document, SAMPLE_TXT, embedder, chunker_from_settings(embedder))
    assert (await client.get(f"/documents/{doc_id}/chunks")).json()["total"] >= 1
    assert OrgContext(admin_a.org_id, admin_a.id, Role.ADMIN)  # org A really owns it

    client.cookies.clear()
    csrf_b = await login(client, "admin@harrow.example", password)
    assert (await client.get("/documents")).json()["total"] == 0
    for path in (
        f"/documents/{doc_id}",
        f"/documents/{doc_id}/chunks",
        f"/documents/{doc_id}/file",
    ):
        assert (await client.get(path)).status_code == 404, path
    reprocess = await client.post(
        f"/documents/{doc_id}/reprocess", headers={"X-CSRF-Token": csrf_b}
    )
    assert reprocess.status_code == 404


async def test_org_b_can_upload_the_same_file_independently(
    client: AsyncClient, session: AsyncSession
) -> None:
    """Duplicate detection is per org: the same bytes in another tenant is not a conflict."""
    password = get_settings().demo_password
    await seed_orgs(session, password)
    csrf_a = await login(client, "admin@kestrel.example", password)
    assert (await _upload(client, csrf_a, "a.txt", SAMPLE_TXT)).status_code == 201
    client.cookies.clear()
    csrf_b = await login(client, "admin@harrow.example", password)
    assert (await _upload(client, csrf_b, "a.txt", SAMPLE_TXT)).status_code == 201
