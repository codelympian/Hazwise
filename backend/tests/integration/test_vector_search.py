"""pgvector search correctness under filters, mixed models, and the eval's in-memory twin."""

import uuid

import numpy as np
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.roles import Role
from app.db.models import Document, DocumentChunk, User
from app.db.repositories.base import OrgContext
from app.documents.service import create_document
from app.embeddings.fastembed_provider import FastEmbedProvider
from app.evaluation.vector_memory import InMemoryVectorSearcher
from app.ingestion.pipeline import ingest
from app.retrieval.search import PgVectorSearcher, scoped_chunks
from app.retrieval.types import RetrievalFilters
from app.seed import seed_orgs
from app.storage.local import get_storage
from app.worker.ingest import chunker_from_settings

QUERY = "Who may remove a personal lockout lock?"
DOC_A = b"""Lock Removal Rules
==================

1. Removal

A personal lockout lock may only be removed by its owner, or with written authorisation.
"""
DOC_A2 = b"""Scaffold Rules
==============

1. Inspection

Scaffolds are inspected every seven days and after any alteration.
"""


async def _ctx(session: AsyncSession, email: str) -> OrgContext:
    user = (await session.execute(select(User).where(User.email == email))).scalar_one()
    return OrgContext(user.org_id, user.id, Role(user.role))


async def _ingest(
    session: AsyncSession, ctx: OrgContext, name: str, data: bytes, embedder: FastEmbedProvider
) -> uuid.UUID:
    created = await create_document(session, ctx, get_storage(), name, data, max_bytes=10_000_000)
    doc_id = created.id
    document = await session.get(Document, doc_id)
    assert document is not None
    await ingest(session, document, data, embedder, chunker_from_settings(embedder))
    return doc_id


@pytest.fixture
async def orgs(session: AsyncSession, embedder: FastEmbedProvider) -> tuple[OrgContext, OrgContext]:
    await seed_orgs(session, get_settings().demo_password)
    org_a = await _ctx(session, "admin@kestrel.example")
    org_b = await _ctx(session, "admin@harrow.example")
    await _ingest(session, org_a, "lock.txt", DOC_A, embedder)
    await _ingest(session, org_a, "scaffold.txt", DOC_A2, embedder)
    return org_a, org_b


async def _crowd_org_b(
    session: AsyncSession, org_b: OrgContext, embedder: FastEmbedProvider, n: int
) -> None:
    """Give org B many chunks whose vectors sit right next to the query vector."""
    doc_id = await _ingest(session, org_b, "b.txt", b"Org B filler document.\n", embedder)
    q = np.asarray(embedder.embed_query(QUERY), dtype=np.float32)
    rng = np.random.default_rng(7)
    for i in range(n):
        v = q + rng.normal(0, 0.02, q.shape).astype(np.float32)
        session.add(
            DocumentChunk(
                org_id=org_b.org_id,
                document_id=doc_id,
                chunk_index=1000 + i,
                header="Org B filler",
                body=f"filler {i}",
                section_path="",
                token_count=5,
                embedding=(v / np.linalg.norm(v)).tolist(),
                embedding_model=embedder.model_id,
            )
        )
    await session.commit()


async def _force_hnsw(session: AsyncSession) -> None:
    """Make the planner use the HNSW index, as it would on a large table."""
    for setting in ("enable_seqscan", "enable_bitmapscan", "enable_sort"):
        await session.execute(text(f"SET LOCAL {setting} = off"))


async def test_small_org_still_gets_its_results_when_another_org_dominates(
    session: AsyncSession, orgs: tuple[OrgContext, OrgContext], embedder: FastEmbedProvider
) -> None:
    org_a, org_b = orgs
    await _crowd_org_b(session, org_b, embedder, n=1500)
    a_chunks = (
        (
            await session.execute(
                select(DocumentChunk.id).where(DocumentChunk.org_id == org_a.org_id)
            )
        )
        .scalars()
        .all()
    )

    # 1) The plan really uses the HNSW index (otherwise this test proves nothing).
    await _force_hnsw(session)
    q = embedder.embed_query(QUERY)
    stmt = (
        scoped_chunks(org_a, RetrievalFilters())
        .order_by(DocumentChunk.embedding.cosine_distance(q))
        .limit(30)
    )
    plan = "\n".join(
        (
            await session.execute(
                text("EXPLAIN " + str(stmt.compile(compile_kwargs={"literal_binds": True})))
            )
        ).scalars()
    )
    assert "ix_document_chunks_embedding_hnsw" in plan

    # 2) The failure is real: without iterative scan, HNSW's candidates are all org B's.
    await session.execute(text("SET LOCAL hnsw.iterative_scan = off"))
    await session.execute(text("SET LOCAL hnsw.ef_search = 40"))
    plain = (await session.execute(stmt)).all()
    assert len(plain) < len(a_chunks)

    # 3) The production searcher turns iterative scan on and gets every org A chunk.
    hits = await PgVectorSearcher(embedder).search(session, org_a, QUERY, RetrievalFilters(), 30)
    assert len(hits) == len(a_chunks)
    assert hits[0].filename == "lock.txt"
    await session.rollback()


async def test_vectors_from_another_model_are_never_compared(
    session: AsyncSession, orgs: tuple[OrgContext, OrgContext], embedder: FastEmbedProvider
) -> None:
    org_a, _ = orgs
    doc_id = (
        (await session.execute(select(Document.id).where(Document.org_id == org_a.org_id)))
        .scalars()
        .first()
    )
    session.add(
        DocumentChunk(
            org_id=org_a.org_id,
            document_id=doc_id,
            chunk_index=999,
            header="Stale",
            body="left over from a previous embedding model",
            section_path="",
            token_count=5,
            embedding=embedder.embed_query(QUERY),  # a perfect match, but the wrong model
            embedding_model="some-older-model@0000",
        )
    )
    await session.commit()
    hits = await PgVectorSearcher(embedder).search(session, org_a, QUERY, RetrievalFilters(), 30)
    assert hits and all(h.header != "Stale" for h in hits)


async def test_eval_in_memory_searcher_matches_the_production_path(
    session: AsyncSession, orgs: tuple[OrgContext, OrgContext], embedder: FastEmbedProvider
) -> None:
    """The model comparison swaps only the vector scoring: with the same vectors it must
    rank exactly like pgvector (same chunks, scope and filters)."""
    org_a, _ = orgs
    rows = (
        await session.execute(
            select(DocumentChunk.id, DocumentChunk.embedding).where(
                DocumentChunk.org_id == org_a.org_id
            )
        )
    ).all()
    memory = InMemoryVectorSearcher(
        embedder.model_id,
        lambda t: np.array(embedder.embed_query(t)),
        {r.id: np.asarray(r.embedding) for r in rows},
    )
    for filters in (RetrievalFilters(), RetrievalFilters(doc_types=("procedure",))):
        prod = await PgVectorSearcher(embedder).search(session, org_a, QUERY, filters, 10)
        mem = await memory.search(session, org_a, QUERY, filters, 10)
        assert [c.chunk_id for c in mem] == [c.chunk_id for c in prod]
