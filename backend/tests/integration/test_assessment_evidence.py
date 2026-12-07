"""Evidence gathering on real Postgres with the real embedding model.

What matters here, beyond the pure scoring (unit tests): the SQL finds incidents by
shared codes, never reaches another org, and the retriever only brings procedures,
permits and JSAs, not incident reports.
"""

import uuid
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.assessments.evidence import EvidenceTarget, evidence_strength, gather_evidence
from app.config import get_settings
from app.core.roles import Role
from app.db.models import Document, Incident, User
from app.db.repositories.base import OrgContext
from app.documents.service import create_document
from app.embeddings.fastembed_provider import FastEmbedProvider
from app.ingestion.pipeline import ingest
from app.retrieval.search import PgVectorSearcher
from app.retrieval.service import Retriever
from app.retrieval.types import RetrievalConfig
from app.seed import seed_orgs
from app.storage.local import get_storage
from app.worker.ingest import chunker_from_settings

HOT_WORK_PROCEDURE = b"""Hot Work Procedure SP-12
========================

Document Type: Safety procedure
Site: Alpha Site (fictional)

1. Hot Work Near Fuel

No grinding, welding or cutting within 15 m of a fuel transfer. Gas test the area for
flammable vapour before work starts and keep a fire watch for 30 minutes after.
"""

HOT_WORK_NEAR_MISS = b"""Near Miss Report NM-9200
========================

Date of Incident: 2025-03-02
Site: Alpha Site (fictional)

1. Summary

Grinding sparks landed near a fuel bowser during a fuel transfer; no ignition.
"""

NAMES = {
    "hot_work": "Hot work",
    "fuel_transfer": "Fuel transfer",
    "flammable_atmosphere": "Flammable atmosphere",
}
TARGET = EvidenceTarget(
    key="R-HW-FUEL-01",
    hazard="flammable_atmosphere",
    activities=("hot_work", "fuel_transfer"),
    query="Hot work near fuel transfer: Flammable atmosphere",
)


async def _ctx(session: AsyncSession, email: str) -> OrgContext:
    user = (await session.execute(select(User).where(User.email == email))).scalar_one()
    return OrgContext(user.org_id, user.id, Role(user.role))


def _incident(org_id: uuid.UUID, ref: str, summary: str, **values: Any) -> Incident:
    base: dict[str, Any] = {
        "org_id": org_id,
        "incident_ref": ref,
        "title": f"Incident {ref}",
        "summary": summary,
        "incident_type": "near_miss",
        "incident_date": date(2025, 1, 1),
    }
    base.update(values)
    return Incident(**base)


async def _setup(
    session: AsyncSession, embedder: FastEmbedProvider
) -> tuple[OrgContext, dict[str, Incident]]:
    await seed_orgs(session, get_settings().demo_password)
    ours = await _ctx(session, "admin@kestrel.example")
    theirs = await _ctx(session, "admin@harrow.example")

    summaries = {
        "IR-FULL": "Vapour from a fuel bowser ignited when grinding started nearby.",
        "IR-HAZ": "Flammable vapour built up in a tank during cleaning.",
        "IR-NONE": "A dropped spanner from the scaffold narrowly missed a fitter.",
        "IR-THEIRS": "Vapour from a fuel bowser ignited when grinding started nearby.",
    }
    vectors = dict(zip(summaries, embedder.embed_passages(list(summaries.values())), strict=True))
    incidents = {
        "IR-FULL": _incident(
            ours.org_id,
            "IR-FULL",
            summaries["IR-FULL"],
            activity_codes=["hot_work", "fuel_transfer"],
            hazard_codes=["flammable_atmosphere"],
            summary_embedding=vectors["IR-FULL"],
        ),
        "IR-HAZ": _incident(
            ours.org_id,
            "IR-HAZ",
            summaries["IR-HAZ"],
            activity_codes=["tank_cleaning"],
            hazard_codes=["flammable_atmosphere"],
            summary_embedding=vectors["IR-HAZ"],
        ),
        "IR-NONE": _incident(
            ours.org_id,
            "IR-NONE",
            summaries["IR-NONE"],
            activity_codes=["work_at_height"],
            hazard_codes=["falling_objects"],
            summary_embedding=vectors["IR-NONE"],
        ),
        "IR-THEIRS": _incident(
            theirs.org_id,
            "IR-THEIRS",
            summaries["IR-THEIRS"],
            activity_codes=["hot_work", "fuel_transfer"],
            hazard_codes=["flammable_atmosphere"],
            summary_embedding=vectors["IR-THEIRS"],
        ),
    }
    session.add_all(incidents.values())
    await session.commit()

    chunker = chunker_from_settings(embedder)
    for ctx, name, data in (
        (ours, "sp-12.txt", HOT_WORK_PROCEDURE),
        (ours, "nm-9200.txt", HOT_WORK_NEAR_MISS),
        (theirs, "sp-12.txt", HOT_WORK_PROCEDURE),
    ):
        created = await create_document(session, ctx, get_storage(), name, data, max_bytes=10**7)
        doc = await session.get(Document, created.id)
        assert doc is not None
        await ingest(session, doc, data, embedder, chunker)
    return ours, incidents


async def test_incidents_and_procedures_for_a_finding(
    session: AsyncSession, embedder: FastEmbedProvider
) -> None:
    ours, incidents = await _setup(session, embedder)
    retriever = Retriever(
        session,
        ours,
        PgVectorSearcher(embedder),
        None,
        RetrievalConfig(mode="hybrid", candidates=10, top_n=5),
    )

    found = await gather_evidence(
        session, ours.org_id, [TARGET], names=NAMES, embedder=embedder, retriever=retriever
    )
    items = found[TARGET.key]

    shown = [i.incident_id for i in items if i.evidence_type == "incident"]
    assert shown == [incidents["IR-FULL"].id, incidents["IR-HAZ"].id]  # best first, never theirs
    best = items[0]
    assert best.title == "IR-FULL · Incident IR-FULL"
    assert best.explanation.startswith(
        "same hazard: Flammable atmosphere; same activities: Hot work, Fuel transfer"
    )
    assert best.shares_hazard and best.shares_activity

    chunks = [i for i in items if i.evidence_type == "chunk"]
    assert chunks, "the hot work procedure should be found"
    docs = {
        d.id: d
        for d in (
            await session.execute(
                select(Document).where(Document.id.in_([c.document_id for c in chunks]))
            )
        ).scalars()
    }
    assert all(d.org_id == ours.org_id and d.doc_type == "procedure" for d in docs.values())
    assert chunks[0].explanation.startswith("Procedure found by search for:")
    assert "15 m" in chunks[0].excerpt
    assert evidence_strength(items) == "strong"


async def test_without_models_incidents_still_rank_on_shared_codes(
    session: AsyncSession, embedder: FastEmbedProvider
) -> None:
    ours, incidents = await _setup(session, embedder)

    found = await gather_evidence(
        session, ours.org_id, [TARGET], names=NAMES, embedder=None, retriever=None
    )
    items = found[TARGET.key]

    assert [i.incident_id for i in items] == [incidents["IR-FULL"].id, incidents["IR-HAZ"].id]
    assert all("similar description" not in i.explanation for i in items)
