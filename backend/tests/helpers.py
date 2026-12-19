"""Helpers shared by integration tests (importing from conftest is a pytest anti-pattern)."""

import uuid
from email.message import EmailMessage

from httpx import AsyncClient

TEST_PASSWORD = "correct-horse-battery"


class FakeQueue:
    """Records enqueued jobs instead of sending them to Redis/Arq. Set `broken` to make
    enqueueing fail, as it does when Redis is down."""

    def __init__(self) -> None:
        self.ingest_jobs: list[uuid.UUID] = []
        self.analysis_jobs: list[uuid.UUID] = []
        self.password_reset_jobs: list[str] = []
        self.broken = False

    async def enqueue_ingest(self, document_id: uuid.UUID) -> None:
        self.ingest_jobs.append(document_id)

    async def enqueue_analysis(self, assessment_id: uuid.UUID) -> None:
        if self.broken:
            raise ConnectionError("redis unavailable")
        self.analysis_jobs.append(assessment_id)

    async def enqueue_password_reset(self, email: str) -> None:
        if self.broken:
            raise ConnectionError("redis unavailable")
        self.password_reset_jobs.append(email)


class FakeMailer:
    """Keeps sent messages instead of talking to SMTP. Set `error` to make sending fail."""

    def __init__(self, error: Exception | None = None) -> None:
        self.sent: list[EmailMessage] = []
        self.error = error

    async def send(self, message: EmailMessage) -> None:
        if self.error is not None:
            raise self.error
        self.sent.append(message)


async def register(
    client: AsyncClient, email: str, org_name: str = "Test Org", password: str = TEST_PASSWORD
) -> str:
    """Register a new org + admin. The client keeps the session cookie. Returns the CSRF token."""
    response = await client.post(
        "/auth/register",
        json={
            "org_name": org_name,
            "full_name": "Test Admin",
            "email": email,
            "password": password,
        },
    )
    assert response.status_code == 201, response.text
    return str(response.json()["csrf_token"])


async def login(client: AsyncClient, email: str, password: str = TEST_PASSWORD) -> str:
    response = await client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return str(response.json()["csrf_token"])


async def set_technical_details(client: AsyncClient, csrf: str, on: bool) -> None:
    """Turn the signed-in user's "Show technical details" preference on or off (ADR-090)."""
    response = await client.patch(
        "/auth/me/preferences",
        headers={"X-CSRF-Token": csrf},
        json={"show_technical_details": on},
    )
    assert response.status_code == 200, response.text
