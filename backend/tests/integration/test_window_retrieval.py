"""Window search, BM25 and the windows ranking on real Postgres with the real models (ADR-093)."""

import uuid
from collections.abc import Sequence
from typing import Any

import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import ChunkWindow, DocumentChunk
from app.db.repositories.base import OrgContext
from app.embed_windows import embed_missing_windows
from app.embeddings.fastembed_provider import FastEmbedProvider
from app.ingestion.pipeline import build_windows
from app.ingestion.windows import STARTER_VERSION, WINDOW_VERSION
from app.retrieval.rerank import CrossEncoderReranker
from app.retrieval.search import PgVectorSearcher, bm25_search
from app.retrieval.service import Retriever
from app.retrieval.types import RetrievalConfig, RetrievalFilters, RetrievalMode
from app.seed import seed_orgs
from tests.integration.test_retrieval import (
    HOT_WORK_REPORT,
    LOTO_PROCEDURE,
    ORG_B_SECRET,
    _ctx,
    _ingest,
)

WINDOW_MODES: list[RetrievalMode] = ["hybrid_windows", "hybrid_windows_rerank"]


@pytest.fixture(scope="module")
def reranker() -> CrossEncoderReranker:
    return CrossEncoderReranker(get_settings())


@pytest.fixture
async def orgs(session: AsyncSession, embedder: FastEmbedProvider) -> tuple[OrgContext, OrgContext]:
    await seed_orgs(session, get_settings().demo_password)
    org_a = await _ctx(session, "admin@kestrel.example")
    org_b = await _ctx(session, "admin@harrow.example")
    await _ingest(session, org_a, "sp-99.txt", LOTO_PROCEDURE, embedder)
    await _ingest(session, org_a, "nm-9100.txt", HOT_WORK_REPORT, embedder)
    await _ingest(session, org_b, "rw-9001.txt", ORG_B_SECRET, embedder)
    return org_a, org_b


def _retriever(
    session: AsyncSession,
    ctx: OrgContext,
    embedder: FastEmbedProvider,
    reranker: CrossEncoderReranker,
    mode: RetrievalMode,
    max_per_document: int = 0,
) -> Retriever:
    config = RetrievalConfig(mode=mode, rerank_candidates=12, max_per_document=max_per_document)
    return Retriever(session, ctx, PgVectorSearcher(embedder), reranker, config)


@pytest.mark.parametrize("mode", WINDOW_MODES)
async def test_the_window_modes_find_the_document_and_never_cross_tenants(
    session: AsyncSession,
    orgs: tuple[OrgContext, OrgContext],
    embedder: FastEmbedProvider,
    reranker: CrossEncoderReranker,
    mode: RetrievalMode,
) -> None:
    org_a, org_b = orgs
    found = await _retriever(session, org_a, embedder, reranker, mode).retrieve(
        "Who can remove a lockout tagout lock?"
    )
    assert found.chunks[0].filename == "sp-99.txt"
    secret = "pelletizer cutter hub molten polymer"
    leaked = await _retriever(session, org_a, embedder, reranker, mode).retrieve(secret)
    assert all(c.filename != "rw-9001.txt" for c in leaked.chunks)
    own = await _retriever(session, org_b, embedder, reranker, mode).retrieve(secret)
    assert own.chunks[0].filename == "rw-9001.txt"


async def test_window_search_returns_each_chunk_once_and_applies_filters(
    session: AsyncSession, orgs: tuple[OrgContext, OrgContext], embedder: FastEmbedProvider
) -> None:
    org_a, _ = orgs
    searcher = PgVectorSearcher(embedder)
    vector = await searcher.embed("grinding sparks in a drain")
    hits = await searcher.search_windows(session, org_a, vector, RetrievalFilters(), 30)
    ids = [h.chunk_id for h in hits]
    assert len(ids) == len(set(ids)) and hits[0].filename == "nm-9100.txt"
    only = await searcher.search_windows(
        session, org_a, vector, RetrievalFilters(doc_types=("procedure",)), 30
    )
    assert only and {h.doc_type for h in only} == {"procedure"}


async def test_windows_from_another_model_are_never_compared(
    session: AsyncSession, orgs: tuple[OrgContext, OrgContext], embedder: FastEmbedProvider
) -> None:
    org_a, _ = orgs
    await session.execute(update(ChunkWindow).values(embedding_model="older@0"))
    searcher = PgVectorSearcher(embedder)
    vector = await searcher.embed("lock")
    assert await searcher.search_windows(session, org_a, vector, RetrievalFilters(), 30) == []


def _report(name: str, words: str) -> bytes:
    title = f"Incident Report {name}"
    return f"{title}\n{'=' * len(title)}\n\n1. Summary\n\n{words}\n".encode()


async def test_bm25_puts_the_rare_word_above_the_common_one(
    session: AsyncSession, embedder: FastEmbedProvider
) -> None:
    """The Q19 failure: a word in every report outvoted the one word that mattered."""
    await seed_orgs(session, get_settings().demo_password)
    org_a = await _ctx(session, "admin@kestrel.example")
    for i in range(4):
        text = f"The warehouse crew checked warehouse bay {i}. The warehouse was then locked."
        await _ingest(session, org_a, f"ir-{i}.txt", _report(f"IR-{i}", text), embedder)
    await _ingest(
        session,
        org_a,
        "ir-rare.txt",
        _report("IR-9", "A dispatcher took the call from the warehouse."),
        embedder,
    )
    hits = await bm25_search(session, org_a, "warehouse dispatcher", [], RetrievalFilters(), 10)
    assert hits[0].filename == "ir-rare.txt"
    assert len(hits) == 5


async def test_bm25_matches_a_glossary_alternative_and_survives_an_empty_query(
    session: AsyncSession, orgs: tuple[OrgContext, OrgContext]
) -> None:
    org_a, org_b = orgs
    filters = RetrievalFilters()
    hits = await bm25_search(session, org_a, "LOTO", ["lockout tagout"], filters, 10)
    assert [h.filename for h in hits] == ["sp-99.txt"]
    assert await bm25_search(session, org_a, "the of and", [], filters, 10) == []
    assert await bm25_search(session, org_b, "lockout", ["lockout tagout"], filters, 10) == []


async def test_a_question_that_names_a_report_can_use_more_of_it(
    session: AsyncSession, embedder: FastEmbedProvider, reranker: CrossEncoderReranker
) -> None:
    await seed_orgs(session, get_settings().demo_password)
    org_a = await _ctx(session, "admin@kestrel.example")
    para = (
        "Pump seal checks at Zephyrine were recorded by the operator in the shift log, "
        "and the seal on unit {i} was replaced after wear was found on the pump shaft. "
    )
    sections = "\n".join(f"{i}. Finding {i}\n\n{para.format(i=i) * 4}\n" for i in range(1, 8))
    await _ingest(
        session, org_a, "zephyrine.txt", f"Survey\n======\n\n{sections}".encode(), embedder
    )
    for i in range(8):
        words = f"The pump seal on unit {i} was replaced after wear was found on the shaft."
        await _ingest(session, org_a, f"ir-{i}.txt", _report(f"IR-{i}", words), embedder)

    async def from_survey(question: str) -> int:
        retriever = _retriever(
            session, org_a, embedder, reranker, "hybrid_windows", max_per_document=2
        )
        chunks = (await retriever.retrieve(question)).chunks
        return sum(c.filename == "zephyrine.txt" for c in chunks)

    assert await from_survey("why was the pump seal replaced?") <= 2
    assert await from_survey("Why was the pump seal replaced at Zephyrine?") > 2


async def test_old_documents_are_upgraded_in_place_once(
    session: AsyncSession, orgs: tuple[OrgContext, OrgContext], embedder: FastEmbedProvider
) -> None:
    """After the migration a chunk has one starter window. The upgrade replaces it, keeps
    the chunk (so saved citations still resolve), and does nothing the second time."""
    org_a, _ = orgs
    chunk_ids = set((await session.execute(select(DocumentChunk.id))).scalars())
    await session.execute(delete(ChunkWindow))
    for chunk in (await session.execute(select(DocumentChunk))).scalars():
        session.add(
            ChunkWindow(
                id=uuid.uuid4(),
                org_id=chunk.org_id,
                chunk_id=chunk.id,
                window_index=0,
                version=STARTER_VERSION,
                text=chunk.body,
                embedding=list(chunk.embedding),
                embedding_model=chunk.embedding_model,
            )
        )
    await session.commit()
    searcher = PgVectorSearcher(embedder)
    vector = await searcher.embed("lockout lock removal")
    before = await searcher.search_windows(session, org_a, vector, RetrievalFilters(), 5)
    assert before[0].filename == "sp-99.txt"  # searchable before the upgrade
    await session.commit()

    assert await embed_missing_windows(session, embedder) == 3
    versions = (await session.execute(select(ChunkWindow.version).distinct())).scalars().all()
    assert versions == [WINDOW_VERSION]
    assert set((await session.execute(select(DocumentChunk.id))).scalars()) == chunk_ids
    assert await embed_missing_windows(session, embedder) == 0


async def test_deleting_chunks_deletes_their_windows(
    session: AsyncSession, orgs: tuple[OrgContext, OrgContext]
) -> None:
    assert await session.scalar(select(func.count()).select_from(ChunkWindow))
    await session.execute(delete(DocumentChunk))
    assert await session.scalar(select(func.count()).select_from(ChunkWindow)) == 0


async def test_a_document_deleted_during_the_upgrade_is_skipped(
    session: AsyncSession,
    orgs: tuple[OrgContext, OrgContext],
    embedder: FastEmbedProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Embedding takes minutes, and a user can reprocess or delete the document meanwhile."""
    org_a, _ = orgs
    await session.execute(update(ChunkWindow).values(version=STARTER_VERSION))
    await session.commit()

    async def delete_then_build(org_id: uuid.UUID, *args: Any) -> list[ChunkWindow]:
        if org_id == org_a.org_id:
            await session.execute(delete(DocumentChunk).where(DocumentChunk.org_id == org_id))
            await session.commit()
        return await build_windows(org_id, *args)

    monkeypatch.setattr("app.embed_windows.build_windows", delete_then_build)
    assert await embed_missing_windows(session, embedder) == 1  # the other org's document
    left = (await session.execute(select(ChunkWindow.org_id).distinct())).scalars().all()
    assert left == [orgs[1].org_id]


async def test_the_reranker_reads_the_best_window_or_the_chunk_if_there_is_none(
    session: AsyncSession, orgs: tuple[OrgContext, OrgContext], embedder: FastEmbedProvider
) -> None:
    org_a, _ = orgs
    seen: list[str] = []

    class Recorder:
        model_id = "recorder"
        max_tokens = 256

        def set_max_tokens(self, max_tokens: int) -> None: ...

        def score(self, query: str, passages: Sequence[str]) -> list[float]:
            seen.extend(passages)
            return [0.0] * len(passages)

    config = RetrievalConfig(mode="hybrid_windows_rerank", rerank_candidates=12)
    retriever = Retriever(session, org_a, PgVectorSearcher(embedder), Recorder(), config)
    question = "Who can remove a lockout tagout lock?"
    await retriever.retrieve(question)
    windows = set((await session.execute(select(ChunkWindow.text))).scalars())
    assert seen and set(seen) <= windows

    seen.clear()
    await session.execute(delete(ChunkWindow))
    found = await retriever.retrieve(question)  # keyword search and BM25 still work
    assert found.chunks[0].filename == "sp-99.txt"
    assert found.chunks[0].text in seen
