"""The evaluation index: the org-A synthetic corpus, ingested into a separate database.

- Lives in its own database (`safeops_eval`), never the dev or test database.
- One organization per chunking configuration, so two chunk sizes can coexist,
  kept apart by the same tenant scoping as real data.
- Reused while its fingerprint (corpus files + model + chunking settings) is
  unchanged. Otherwise that org is dropped and rebuilt.
"""

import asyncio
import hashlib
import json
import os
import uuid
from dataclasses import dataclass

from alembic.config import Config
from sqlalchemy import select, text, true
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from alembic import command
from app.config import get_settings
from app.core.roles import Role
from app.db.models import Document, DocumentChunk, Organization, User
from app.db.repositories.base import OrgContext
from app.embeddings.base import EmbeddingProvider
from app.evaluation.dataset import CORPUS_ROOT, REPO_ROOT, RetrievalCase
from app.ingestion.chunker import Chunker, ChunkingConfig
from app.ingestion.pipeline import ingest
from app.ingestion.validate import validate_upload

# Bump when ingestion or ranking logic changes: forces a rebuild. v2: stable tie-break.
INDEX_VERSION = "2"


@dataclass(frozen=True)
class ChunkSettings:
    target_tokens: int = 400
    overlap_ratio: float = 0.12

    @property
    def slug(self) -> str:
        return f"eval-t{self.target_tokens}-o{round(self.overlap_ratio * 100)}"


def eval_database_url() -> str:
    explicit = os.environ.get("EVAL_DATABASE_URL")
    if explicit:
        return explicit
    url = make_url(get_settings().database_url).set(database="safeops_eval")
    return url.render_as_string(hide_password=False)


async def _ensure_database(url: str) -> None:
    target = make_url(url)
    admin = create_async_engine(target.set(database="postgres"), isolation_level="AUTOCOMMIT")
    async with admin.connect() as conn:
        exists = await conn.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": target.database}
        )
        if not exists:
            await conn.execute(text(f'CREATE DATABASE "{target.database}"'))
    await admin.dispose()
    config = Config(str(REPO_ROOT / "backend" / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "backend" / "alembic"))
    config.attributes["database_url"] = url
    # Alembic's env.py runs its own event loop, so it needs a thread of its own.
    await asyncio.to_thread(command.upgrade, config, "head")


def _corpus_files() -> list[str]:
    manifest = json.loads((CORPUS_ROOT / "manifest.json").read_text(encoding="utf-8"))
    return [entry["path"] for entry in manifest if entry["org"] == "A"]


def _fingerprint(files: list[str], embedder: EmbeddingProvider, chunking: ChunkSettings) -> str:
    digest = hashlib.sha256(f"{INDEX_VERSION}|{embedder.model_id}|{chunking}".encode())
    for rel in files:
        digest.update(rel.encode())
        digest.update((CORPUS_ROOT / rel).read_bytes())
    return digest.hexdigest()[:16]


@dataclass
class EvalIndex:
    sessionmaker: async_sessionmaker[AsyncSession]
    ctx: OrgContext
    chunking: ChunkSettings
    fingerprint: str
    chunk_count: int

    async def gold_counts(
        self, cases: list[RetrievalCase], restrict: tuple[uuid.UUID, ...] = ()
    ) -> dict[str, int]:
        """How many chunks in this index (or in the sample `restrict`) are gold for each case:
        the Recall@k denominator."""
        async with self.sessionmaker() as session:
            rows = (
                await session.execute(
                    select(Document.filename, DocumentChunk.header, DocumentChunk.body)
                    .join(Document, Document.id == DocumentChunk.document_id)
                    .where(
                        DocumentChunk.org_id == self.ctx.org_id,
                        DocumentChunk.id.in_(restrict) if restrict else true(),
                    )
                )
            ).all()
        return {
            case.id: sum(case.is_gold(r.filename, f"{r.header}\n{r.body}") for r in rows)
            for case in cases
        }

    async def chunk_texts(self) -> list[tuple[uuid.UUID, str, str]]:
        """(chunk id, filename, header + body) for every chunk, in a stable order."""
        async with self.sessionmaker() as session:
            rows = (
                await session.execute(
                    select(
                        DocumentChunk.id,
                        Document.filename,
                        DocumentChunk.header,
                        DocumentChunk.body,
                    )
                    .join(Document, Document.id == DocumentChunk.document_id)
                    .where(DocumentChunk.org_id == self.ctx.org_id)
                    .order_by(DocumentChunk.id)
                )
            ).all()
        return [(r.id, r.filename, f"{r.header}\n{r.body}") for r in rows]

    async def stored_vectors(self) -> dict[uuid.UUID, list[float]]:
        """The production model's vectors, as stored in pgvector (no re-embedding)."""
        async with self.sessionmaker() as session:
            rows = (
                await session.execute(
                    select(DocumentChunk.id, DocumentChunk.embedding).where(
                        DocumentChunk.org_id == self.ctx.org_id
                    )
                )
            ).all()
        return {r.id: list(r.embedding) for r in rows}


async def build_index(
    embedder: EmbeddingProvider, chunking: ChunkSettings, log: bool = True
) -> EvalIndex:
    url = eval_database_url()
    await _ensure_database(url)
    # pre_ping: long eval runs outlive idle connections (laptop sleep, DB restart).
    engine = create_async_engine(url, pool_pre_ping=True)
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
    files = _corpus_files()
    fingerprint = _fingerprint(files, embedder, chunking)
    name = f"Eval index {fingerprint}"

    async with sessionmaker() as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == chunking.slug))
        ).scalar_one_or_none()
        if org is not None and org.name != name:
            await session.delete(org)  # stale: corpus, model or chunking changed
            await session.commit()
            org = None
        if org is None:
            if log:
                print(f"Building eval index {chunking.slug} ({len(files)} files) ...", flush=True)
            org = Organization(name=name, slug=chunking.slug)
            session.add(org)
            await session.flush()
            user = User(
                org_id=org.id,
                email=f"{chunking.slug}@eval.example",
                full_name="Evaluation",
                password_hash="!",  # noqa: S106 - not a valid hash, so this account can never log in
                role=Role.ADMIN.value,
            )
            session.add(user)
            await session.commit()
            chunker = Chunker(
                embedder,
                ChunkingConfig(
                    target_tokens=chunking.target_tokens,
                    overlap_ratio=chunking.overlap_ratio,
                    max_tokens=get_settings().embedding_max_tokens,
                ),
            )
            for rel in files:
                data = (CORPUS_ROOT / rel).read_bytes()
                validated = validate_upload(rel.rsplit("/", 1)[-1], data, 20 * 1024 * 1024)
                document = Document(
                    org_id=org.id,
                    uploaded_by=user.id,
                    filename=validated.filename,
                    # Eval documents are never read back from storage, so no file is written.
                    storage_key=f"{org.id}/{uuid.uuid4().hex}.{validated.file_type.value}",
                    file_type=validated.file_type.value,
                    size_bytes=validated.size_bytes,
                    sha256=validated.sha256,
                    status="processing",
                    doc_type="other",
                    is_synthetic=True,
                )
                session.add(document)
                await session.flush()
                await ingest(session, document, data, embedder, chunker)
        admin = (await session.execute(select(User).where(User.org_id == org.id))).scalars().first()
        if admin is None:
            raise RuntimeError(f"Eval index {chunking.slug} has no user")
        count = (
            (await session.execute(select(DocumentChunk.id).where(DocumentChunk.org_id == org.id)))
            .scalars()
            .all()
        )
    return EvalIndex(
        sessionmaker=sessionmaker,
        ctx=OrgContext(org_id=org.id, user_id=admin.id, role=Role.ADMIN),
        chunking=chunking,
        fingerprint=fingerprint,
        chunk_count=len(count),
    )
