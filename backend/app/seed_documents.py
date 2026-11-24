"""Load the committed SYNTHETIC corpus into the demo orgs (called by `make seed`).

Org A gets data/synthetic/org_a/**, org B gets data/synthetic/org_b/**. Files go
through the same validation and storage path as a real upload, then onto the
ingestion queue. Re-running is safe: files already loaded are skipped by
duplicate detection.
"""

import asyncio
from pathlib import Path

from arq import create_pool
from arq.connections import RedisSettings
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.roles import Role
from app.db.models import Organization, User
from app.db.repositories.base import OrgContext
from app.documents.service import DuplicateDocumentError, create_document
from app.logging_config import get_logger
from app.storage.local import get_storage
from app.worker.queue import ArqJobQueue

_log = get_logger("app.seed")
CORPUS_FOR_ORG = {"kestrel-energy-demo": "org_a", "harrow-petrochem-demo": "org_b"}
_EXTENSIONS = {".pdf", ".docx", ".txt", ".csv"}


async def _admin_context(session: AsyncSession, slug: str) -> OrgContext:
    row = (
        await session.execute(
            select(Organization.id, User.id)
            .join(User, User.org_id == Organization.id)
            .where(Organization.slug == slug, User.role == Role.ADMIN.value)
            .order_by(User.created_at)
            .limit(1)
        )
    ).one()
    return OrgContext(org_id=row[0], user_id=row[1], role=Role.ADMIN)


def _corpus(root: Path) -> dict[str, list[tuple[str, bytes]]]:
    """Read the corpus files per org folder (plain blocking I/O, run in a thread)."""
    if not root.is_dir():
        raise SystemExit(f"Synthetic corpus not found at {root}. Is the data/ folder mounted?")
    return {
        folder: [
            (path.name, path.read_bytes())
            for path in sorted((root / folder).rglob("*"))
            if path.suffix in _EXTENSIONS
        ]
        for folder in CORPUS_FOR_ORG.values()
    }


async def seed_documents(session: AsyncSession) -> dict[str, int]:
    settings = get_settings()
    corpus = await asyncio.to_thread(_corpus, Path(settings.synthetic_data_dir))

    pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    queue = ArqJobQueue(pool)
    counts = {"queued": 0, "skipped": 0}
    try:
        for slug, folder in CORPUS_FOR_ORG.items():
            ctx = await _admin_context(session, slug)
            for name, data in corpus[folder]:
                try:
                    document = await create_document(
                        session,
                        ctx,
                        get_storage(),
                        name,
                        data,
                        max_bytes=settings.max_upload_mb * 1024 * 1024,
                        is_synthetic=True,
                    )
                except DuplicateDocumentError:
                    counts["skipped"] += 1
                    continue
                await queue.enqueue_ingest(document.id)
                counts["queued"] += 1
    finally:
        await pool.aclose()
    _log.info("seed_documents_complete", **counts)
    return counts
