"""Hybrid retrieval on real Postgres with the real local models."""

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.roles import Role
from app.db.models import Document, User
from app.db.repositories.base import OrgContext
from app.documents.service import create_document
from app.embeddings.fastembed_provider import FastEmbedProvider
from app.ingestion.pipeline import ingest
from app.retrieval.rerank import CrossEncoderReranker
from app.retrieval.search import PgVectorSearcher
from app.retrieval.service import Retriever
from app.retrieval.types import RetrievalConfig, RetrievalFilters, RetrievalMode
from app.seed import seed_orgs
from app.storage.local import get_storage
from app.worker.ingest import chunker_from_settings
from tests.helpers import login

LOTO_PROCEDURE = b"""Lockout Procedure SP-99
=======================

Document Type: Safety procedure
Site: Alpha Site (fictional)

1. Lock Removal

A personal lockout tagout lock may only be removed by its owner. If the owner has left site,
the Electrical Supervisor must authorise removal in writing.
"""

HOT_WORK_REPORT = b"""Near Miss Report NM-9100
========================

Date of Incident: 2025-02-11
Site: Alpha Site (fictional)
Actual Severity: 1

1. Summary

Grinding sparks ignited oily residue in an uncovered drain during hot work near the pipe rack.
"""

ORG_B_SECRET = b"""Incident Investigation Report RW-9001
=====================================

Site: Beta Plant (fictional)

1. Summary

The pelletizer cutter hub was opened while melt pressure remained, ejecting molten polymer.
"""


@pytest.fixture(scope="module")
def reranker() -> CrossEncoderReranker:
    return CrossEncoderReranker(get_settings())


async def _ctx(session: AsyncSession, email: str) -> OrgContext:
    user = (await session.execute(select(User).where(User.email == email))).scalar_one()
    return OrgContext(user.org_id, user.id, Role(user.role))


async def _ingest(
    session: AsyncSession, ctx: OrgContext, name: str, data: bytes, embedder: FastEmbedProvider
) -> None:
    document = await create_document(session, ctx, get_storage(), name, data, max_bytes=10_000_000)
    doc = await session.get(Document, document.id)
    assert doc is not None
    await ingest(session, doc, data, embedder, chunker_from_settings(embedder))


@pytest.fixture
async def corpus(
    session: AsyncSession, embedder: FastEmbedProvider
) -> tuple[OrgContext, OrgContext]:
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
    reranker: CrossEncoderReranker | None,
    mode: RetrievalMode,
    **kw: object,
) -> Retriever:
    settings: dict[str, object] = {"candidates": 10, "top_n": 5, **kw}
    config = RetrievalConfig(mode=mode, **settings)  # type: ignore[arg-type]
    searcher = PgVectorSearcher(embedder)
    return Retriever(session, ctx, searcher, reranker if mode == "hybrid_rerank" else None, config)


@pytest.mark.parametrize("mode", ["vector", "keyword", "hybrid", "hybrid_rerank"])
async def test_every_mode_finds_the_relevant_document(
    session: AsyncSession,
    corpus: tuple[OrgContext, OrgContext],
    embedder: FastEmbedProvider,
    reranker: CrossEncoderReranker,
    mode: RetrievalMode,
) -> None:
    org_a, _ = corpus
    result = await _retriever(session, org_a, embedder, reranker, mode).retrieve(
        "Who can remove a lockout tagout lock?"
    )
    assert result.chunks, mode
    assert result.chunks[0].filename == "sp-99.txt", mode


@pytest.mark.parametrize("mode", ["vector", "keyword", "hybrid", "hybrid_rerank"])
async def test_retrieval_never_crosses_tenants(
    session: AsyncSession,
    corpus: tuple[OrgContext, OrgContext],
    embedder: FastEmbedProvider,
    reranker: CrossEncoderReranker,
    mode: RetrievalMode,
) -> None:
    """Org A searching with org B's exact wording still only gets org A's chunks."""
    org_a, org_b = corpus
    result = await _retriever(session, org_a, embedder, reranker, mode).retrieve(
        "pelletizer cutter hub molten polymer"
    )
    assert all(c.filename != "rw-9001.txt" for c in result.chunks)
    own = await _retriever(session, org_b, embedder, reranker, mode).retrieve(
        "pelletizer cutter hub molten polymer"
    )
    assert own.chunks and own.chunks[0].filename == "rw-9001.txt"


async def test_glossary_expansion_lets_keyword_search_match_acronyms(
    session: AsyncSession, corpus: tuple[OrgContext, OrgContext], embedder: FastEmbedProvider
) -> None:
    org_a, _ = corpus
    query = "LOTO padlock rules"  # the document says "lockout tagout", never "LOTO"
    without = await _retriever(
        session, org_a, embedder, None, "keyword", query_expansion=False
    ).retrieve(query)
    with_expansion = await _retriever(session, org_a, embedder, None, "keyword").retrieve(query)
    assert "sp-99.txt" not in {c.filename for c in without.chunks}
    assert with_expansion.chunks[0].filename == "sp-99.txt"
    assert "lockout tagout" in with_expansion.expanded_terms


EMERGENCY_CALL_REPORT = b"""Incident Report IR-9200
=======================

Site: Alpha Site (fictional)

1. Sequence of Events

The shift operator called 9-1-1 at approximately 05:10 and reported smoke from the store.
"""


async def test_a_question_saying_911_finds_a_report_saying_9_1_1(
    session: AsyncSession, corpus: tuple[OrgContext, OrgContext], embedder: FastEmbedProvider
) -> None:
    org_a, _ = corpus
    await _ingest(session, org_a, "ir-9200.txt", EMERGENCY_CALL_REPORT, embedder)
    # The report spells it "9-1-1", which Postgres splits into 9, -1, -1. The other words
    # aren't in the report, so only the number can match.
    query = "What did the 911 dispatcher hear?"
    without = await _retriever(
        session, org_a, embedder, None, "keyword", query_expansion=False
    ).retrieve(query)
    with_expansion = await _retriever(session, org_a, embedder, None, "keyword").retrieve(query)
    assert "ir-9200.txt" not in {c.filename for c in without.chunks}
    assert with_expansion.chunks[0].filename == "ir-9200.txt"


async def test_a_word_whose_stem_would_stem_again_is_still_found(
    session: AsyncSession, corpus: tuple[OrgContext, OrgContext], embedder: FastEmbedProvider
) -> None:
    """Postgres stems "warehouse" to "warehous", and stemming that again gives a word no
    document has. The query's words must be stemmed once, like the documents'."""
    org_a, _ = corpus
    report = (
        b"Incident Report IR-9300\n=======================\n\n1. Summary\n\nA warehouse fire.\n"
    )
    await _ingest(session, org_a, "ir-9300.txt", report, embedder)
    result = await _retriever(session, org_a, embedder, None, "keyword").retrieve("warehouse")
    assert [c.filename for c in result.chunks] == ["ir-9300.txt"]


async def test_metadata_filters_are_applied_in_sql(
    session: AsyncSession, corpus: tuple[OrgContext, OrgContext], embedder: FastEmbedProvider
) -> None:
    org_a, _ = corpus
    retriever = _retriever(session, org_a, embedder, None, "hybrid")
    only_near_misses = await retriever.retrieve(
        "lock removal", RetrievalFilters(doc_types=("near_miss",))
    )
    assert {c.doc_type for c in only_near_misses.chunks} == {"near_miss"}
    no_site = await retriever.retrieve("lock removal", RetrievalFilters(site="Nowhere"))
    assert no_site.chunks == []


async def test_rerank_records_per_stage_scores(
    session: AsyncSession,
    corpus: tuple[OrgContext, OrgContext],
    embedder: FastEmbedProvider,
    reranker: CrossEncoderReranker,
) -> None:
    org_a, _ = corpus
    result = await _retriever(session, org_a, embedder, reranker, "hybrid_rerank").retrieve(
        "drain ignited by grinding sparks"
    )
    top = result.chunks[0]
    assert top.filename == "nm-9100.txt"
    assert top.rerank_score is not None and top.rrf_score is not None
    assert "rerank_ms" in result.timings_ms


async def test_search_api_is_authenticated_and_org_scoped(
    client: AsyncClient, session: AsyncSession, corpus: tuple[OrgContext, OrgContext]
) -> None:
    assert (await client.get("/search", params={"q": "pelletizer"})).status_code == 401
    await login(client, "admin@kestrel.example", get_settings().demo_password)
    body = (
        await client.get("/search", params={"q": "pelletizer cutter hub", "mode": "hybrid"})
    ).json()
    assert all(hit["filename"] != "rw-9001.txt" for hit in body["hits"])
    body = (
        await client.get("/search", params={"q": "lockout tagout lock removal", "mode": "keyword"})
    ).json()
    assert body["hits"][0]["filename"] == "sp-99.txt"
    assert body["hits"][0]["keyword_rank"] == 1


async def test_search_api_rejects_the_eval_only_blend_mode(
    client: AsyncClient, session: AsyncSession, corpus: tuple[OrgContext, OrgContext]
) -> None:
    # `hybrid_blend` is measured in the eval only (ADR-089). The endpoint loads no
    # reranker for it, so accepting it would end in a 500; it must be a 422.
    await login(client, "admin@kestrel.example", get_settings().demo_password)
    response = await client.get("/search", params={"q": "lockout", "mode": "hybrid_blend"})
    assert response.status_code == 422


@pytest.mark.parametrize("mode", ["vector", "keyword", "hybrid"])
async def test_score_ties_break_on_filename_not_random_ids(
    session: AsyncSession, embedder: FastEmbedProvider, mode: RetrievalMode
) -> None:
    """Identical documents tie on every score. Their order must follow the filename, not
    the random chunk UUIDs, or eval results would change with every index rebuild."""
    await seed_orgs(session, get_settings().demo_password)
    org_a = await _ctx(session, "admin@kestrel.example")
    body = (
        b"Tie Test\n========\n\n1. Rule\n\n"
        b"Gas tests are repeated every two hours during hot work.\n"
    )
    # Ingest in reverse alphabetical order, so creation order can't explain the result.
    for name in ("zeta.txt", "mid.txt", "alpha.txt"):
        await _ingest(session, org_a, name, body.replace(b"Tie Test", name.encode()), embedder)
    result = await _retriever(session, org_a, embedder, None, mode).retrieve(
        "gas tests repeated during hot work"
    )
    names = [c.filename for c in result.chunks]
    assert names == sorted(names), names


def _long_corrosion_report() -> bytes:
    """A survey whose every section is about corrosion: about a dozen chunks of it."""
    finding = (
        "Corrosion was found on pipe spool {i}: external corrosion under insulation had thinned "
        "the wall to below the retirement thickness. Corrosion pitting at support {i} was severe, "
        "and the coating had failed where rainwater collected. The inspector measured the "
        "remaining wall at twelve points around the spool and recorded each reading. Corrosion "
        "of this kind grows faster where the insulation stays wet, so the survey marks spool {i} "
        "as a priority. The corrosion engineer recommended replacing the spool before the next "
        "shutdown, adding drainage at the low point and renewing the coating system. Until then "
        "the line runs at reduced pressure and the corrosion rate is checked every month. "
    )
    sections = "\n".join(
        f"{i}. Inspection Finding {i}\n\n{finding.format(i=i) * 2}\n" for i in range(1, 13)
    )
    return f"Corrosion Survey CS-01\n======================\n\n{sections}".encode()


SHORT_CORROSION = {  # mostly about something else; corrosion is mentioned once
    "ir-9201.txt": b"Incident Report IR-9201\n=======================\n\n1. Summary\n\n"
    b"During a night shift the operator found condensate on the floor of the pump house. The "
    b"area was barriered, the pump was stopped and the supervisor informed. The leak came from "
    b"a drain valve whose body had failed from corrosion. The valve was replaced the next day.\n",
    "ir-9202.txt": b"Incident Report IR-9202\n=======================\n\n1. Summary\n\n"
    b"A contractor leaned on a jetty handrail while mooring a supply boat and the rail moved. "
    b"Nobody fell. The jetty was closed until the rail was inspected, which showed the base "
    b"plate had lost metal to corrosion. All jetty handrails were then checked.\n",
}


@pytest.mark.parametrize("cap", [0, 3])
async def test_one_long_document_does_not_take_every_slot(
    session: AsyncSession, embedder: FastEmbedProvider, cap: int
) -> None:
    await seed_orgs(session, get_settings().demo_password)
    org_a = await _ctx(session, "admin@kestrel.example")
    await _ingest(session, org_a, "cs-01.txt", _long_corrosion_report(), embedder)
    for name, data in SHORT_CORROSION.items():
        await _ingest(session, org_a, name, data, embedder)

    retriever = _retriever(
        session,
        org_a,
        embedder,
        None,
        "hybrid",
        candidates=get_settings().retrieval_candidates,  # production: 30 from each search
        top_n=8,
        max_per_document=cap,
    )
    found = {c.filename for c in (await retriever.retrieve("Where was corrosion found?")).chunks}
    if cap:
        assert found == {"cs-01.txt", "ir-9201.txt", "ir-9202.txt"}
    else:  # without the cap the survey fills every slot: the test can tell the difference
        assert found == {"cs-01.txt"}
