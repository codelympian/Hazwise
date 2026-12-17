"""Ingest a real synthetic document for an integration test (shared by incident tests)."""

import uuid
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.roles import Role
from app.db.models import User
from app.db.repositories.base import OrgContext
from app.documents.service import create_document
from app.embeddings.fastembed_provider import FastEmbedProvider
from app.seed import seed_orgs
from app.storage.local import get_storage
from app.worker.ingest import ingest_document

CORPUS = Path(__file__).resolve().parents[3] / "data" / "synthetic" / "org_a"


@dataclass(frozen=True)
class Ingested:
    """Plain IDs: ORM objects expire when a test re-reads rows the service wrote."""

    id: uuid.UUID
    org_id: uuid.UUID


async def ingest_corpus_file(
    session: AsyncSession, embedder: FastEmbedProvider, relative: str
) -> Ingested:
    """Seed the demo orgs, upload `org_a/<relative>` as org A's admin, and ingest it."""
    path = CORPUS / relative
    return await ingest_bytes(session, embedder, path.name, path.read_bytes())


async def ingest_bytes(
    session: AsyncSession, embedder: FastEmbedProvider, filename: str, data: bytes
) -> Ingested:
    """Seed the demo orgs, upload `data` as org A's admin, and ingest it."""
    await seed_orgs(session, get_settings().demo_password)
    admin = (
        await session.execute(select(User).where(User.email == "admin@kestrel.example"))
    ).scalar_one()
    document = await create_document(
        session,
        OrgContext(admin.org_id, admin.id, Role.ADMIN),
        get_storage(),
        filename,
        data,
        max_bytes=20 * 1024 * 1024,
    )
    ingested = Ingested(document.id, document.org_id)
    assert await ingest_document({"embedder": embedder}, str(ingested.id)) == "ready"
    return ingested
