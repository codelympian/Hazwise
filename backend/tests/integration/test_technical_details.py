"""Technical details and who may reprocess (ADR-090).

Admins always see chunks, token counts, model names and cost. Everyone else sees them
only with their own "Show technical details" preference on, and the API enforces it:
the fields come back null, and the chunk list is refused. The AI provider settings are
for admins only. A document can be reprocessed by an admin or by whoever uploaded it.
"""

import uuid

from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Document, User
from app.embeddings.fastembed_provider import FastEmbedProvider
from app.ingestion.pipeline import ingest
from app.seed import DEMO_ORGS, seed_orgs
from app.worker.ingest import chunker_from_settings
from tests.factories import SAMPLE_TXT
from tests.helpers import TEST_PASSWORD, FakeQueue, login, register, set_technical_details


async def _add_user(client: AsyncClient, admin_csrf: str, email: str, role: str) -> None:
    response = await client.post(
        "/users",
        headers={"X-CSRF-Token": admin_csrf},
        json={
            "full_name": email.split("@")[0],
            "email": email,
            "password": TEST_PASSWORD,
            "role": role,
        },
    )
    assert response.status_code == 201, response.text


async def _as(client: AsyncClient, email: str) -> str:
    client.cookies.clear()
    return await login(client, email)


async def _org(client: AsyncClient, prefix: str) -> dict[str, str]:
    """A fresh org: its admin, two engineers and a reviewer. Returns their emails."""
    people = {
        "admin": f"{prefix}-admin@example.com",
        "engineer": f"{prefix}-eng@example.com",
        "other": f"{prefix}-eng2@example.com",
        "reviewer": f"{prefix}-rev@example.com",
    }
    csrf = await register(client, people["admin"], org_name=f"{prefix} org")
    await _add_user(client, csrf, people["engineer"], "engineer")
    await _add_user(client, csrf, people["other"], "engineer")
    await _add_user(client, csrf, people["reviewer"], "reviewer")
    return people


async def _upload(client: AsyncClient, csrf: str) -> str:
    response = await client.post(
        "/documents",
        headers={"X-CSRF-Token": csrf},
        files={"file": ("a.txt", SAMPLE_TXT, "text/plain")},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


async def _make_ready(session: AsyncSession, doc_id: str) -> None:
    await session.execute(
        update(Document).where(Document.id == uuid.UUID(doc_id)).values(status="ready")
    )
    await session.commit()


# ------------------------------------------------------------------ the preference


async def test_the_preference_is_off_by_default_and_each_user_can_turn_it_on(
    client: AsyncClient,
) -> None:
    people = await _org(client, "pref")
    csrf = await _as(client, people["engineer"])
    me = (await client.get("/auth/me")).json()
    assert me["show_technical_details"] is False
    assert me["technical_details"] is False

    response = await client.patch(
        "/auth/me/preferences",
        headers={"X-CSRF-Token": csrf},
        json={"show_technical_details": True},
    )
    assert response.status_code == 200, response.text
    assert response.json()["technical_details"] is True
    me = (await client.get("/auth/me")).json()
    assert me["show_technical_details"] is True and me["technical_details"] is True


async def test_admins_always_see_technical_details(client: AsyncClient) -> None:
    await register(client, "always-admin@example.com")
    me = (await client.get("/auth/me")).json()
    assert me["show_technical_details"] is False
    assert me["technical_details"] is True


async def test_the_preferences_endpoint_changes_nothing_else(client: AsyncClient) -> None:
    people = await _org(client, "mass")
    csrf = await _as(client, people["engineer"])
    response = await client.patch(
        "/auth/me/preferences",
        headers={"X-CSRF-Token": csrf},
        json={"show_technical_details": True, "role": "admin"},
    )
    assert response.status_code == 422
    assert (await client.get("/auth/me")).json()["user"]["role"] == "engineer"


async def test_the_preferences_endpoint_needs_the_csrf_token(client: AsyncClient) -> None:
    people = await _org(client, "csrf")
    await _as(client, people["engineer"])
    response = await client.patch("/auth/me/preferences", json={"show_technical_details": True})
    assert response.status_code == 403


async def test_the_demo_accounts_have_technical_details_on(session: AsyncSession) -> None:
    await seed_orgs(session, "demo-password-123")
    emails = [u.email for org in DEMO_ORGS for u in org.users]
    # Turned off by hand, then seeded again: seeding turns it back on for demo accounts.
    await session.execute(update(User).values(show_technical_details=False))
    await session.commit()
    await seed_orgs(session, "demo-password-123")
    shown = (
        await session.execute(select(User.show_technical_details).where(User.email.in_(emails)))
    ).scalars()
    assert list(shown) == [True] * len(emails)


# ------------------------------------------------------------------ chunks


async def test_token_and_chunk_counts_need_technical_details_but_the_text_doesnt(
    client: AsyncClient, session: AsyncSession, embedder: FastEmbedProvider
) -> None:
    """The chunk text is the document's own text: the citation viewer shows it to everyone.
    Only the counts are technical details."""
    people = await _org(client, "chunks")
    csrf = await _as(client, people["engineer"])
    doc_id = await _upload(client, csrf)
    document = await session.get(Document, uuid.UUID(doc_id))
    assert document is not None
    await ingest(session, document, SAMPLE_TXT, embedder, chunker_from_settings(embedder))

    chunks = (await client.get(f"/documents/{doc_id}/chunks")).json()
    assert chunks["items"] and chunks["items"][0]["body"]
    assert {c["token_count"] for c in chunks["items"]} == {None}
    assert (await client.get(f"/documents/{doc_id}")).json()["chunk_count"] is None
    assert (await client.get("/documents")).json()["items"][0]["chunk_count"] is None

    await set_technical_details(client, csrf, True)
    chunks = (await client.get(f"/documents/{doc_id}/chunks")).json()
    assert all(c["token_count"] > 0 for c in chunks["items"])
    assert (await client.get(f"/documents/{doc_id}")).json()["chunk_count"] == chunks["total"]

    await _as(client, people["admin"])
    assert (await client.get("/documents")).json()["items"][0]["chunk_count"] == chunks["total"]


# ------------------------------------------------------------------ AI provider settings


async def test_the_public_system_info_says_only_whether_ai_is_mocked(client: AsyncClient) -> None:
    assert (await client.get("/system/info")).json() == {"mock_mode": True}


async def test_the_ai_provider_settings_are_for_admins_only(client: AsyncClient) -> None:
    assert (await client.get("/system/ai")).status_code == 401
    people = await _org(client, "ai")
    csrf = await _as(client, people["engineer"])
    await set_technical_details(client, csrf, True)  # the preference doesn't open it
    assert (await client.get("/system/ai")).status_code == 403

    await _as(client, people["admin"])
    body = (await client.get("/system/ai")).json()
    assert body["llm_provider"] == "mock"
    assert body["embedding_model"] and body["app_env"]


# ------------------------------------------------------------------ reprocess


async def test_the_uploader_or_an_admin_may_reprocess(
    client: AsyncClient, session: AsyncSession, queue: FakeQueue
) -> None:
    people = await _org(client, "reproc")
    csrf = await _as(client, people["engineer"])
    doc_id = await _upload(client, csrf)
    await _make_ready(session, doc_id)

    for someone_else in ("other", "reviewer"):
        csrf = await _as(client, people[someone_else])
        assert (await client.get(f"/documents/{doc_id}")).json()["can_reprocess"] is False
        refused = await client.post(
            f"/documents/{doc_id}/reprocess", headers={"X-CSRF-Token": csrf}
        )
        assert refused.status_code == 403
    assert len(queue.ingest_jobs) == 1  # only the upload

    for allowed in ("engineer", "admin"):
        csrf = await _as(client, people[allowed])
        assert (await client.get(f"/documents/{doc_id}")).json()["can_reprocess"] is True
        response = await client.post(
            f"/documents/{doc_id}/reprocess", headers={"X-CSRF-Token": csrf}
        )
        assert response.status_code == 200, response.text
        await _make_ready(session, doc_id)
    assert len(queue.ingest_jobs) == 3


async def test_a_document_without_a_recorded_uploader_is_reprocessed_by_admins_only(
    client: AsyncClient, session: AsyncSession
) -> None:
    people = await _org(client, "orphan")
    csrf = await _as(client, people["engineer"])
    doc_id = await _upload(client, csrf)
    await session.execute(
        update(Document)
        .where(Document.id == uuid.UUID(doc_id))
        .values(status="ready", uploaded_by=None)  # e.g. the uploader's account was deleted
    )
    await session.commit()
    response = await client.post(f"/documents/{doc_id}/reprocess", headers={"X-CSRF-Token": csrf})
    assert response.status_code == 403
    csrf = await _as(client, people["admin"])
    response = await client.post(f"/documents/{doc_id}/reprocess", headers={"X-CSRF-Token": csrf})
    assert response.status_code == 200


async def test_reprocessing_another_orgs_document_is_404(client: AsyncClient) -> None:
    people = await _org(client, "iso")
    csrf = await _as(client, people["engineer"])
    doc_id = await _upload(client, csrf)
    client.cookies.clear()
    csrf = await register(client, "stranger@example.com", org_name="Other org")
    response = await client.post(f"/documents/{doc_id}/reprocess", headers={"X-CSRF-Token": csrf})
    assert response.status_code == 404
