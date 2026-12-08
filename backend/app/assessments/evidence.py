"""Evidence for each finding (spec §7.4 step 4), computed from data, never by the LLM.

Two kinds, both scoped to the org inside the SQL:

- **Past incidents** that share the finding's hazard or activities (taxonomy codes,
  served by the GIN indexes, ADR-051), ranked by

      0.35 same hazard   0.35 share of the finding's activities   0.30 similar wording

  where "similar wording" is the cosine between the finding's text and the incident
  summary, rescaled as for similar incidents (ADR-043). An incident sharing neither
  hazard nor activity is never evidence, however close its wording. The explanation
  ("same hazard: Flammable atmosphere; same activity: Hot work") is built with the score.
- **Procedures, permits and JSAs** found by the Phase 3 hybrid retriever, filtered to
  those document types. They show how the work is meant to be controlled.

Evidence strength (ADR-063): `strong` when a past incident had the same hazard during
the same activity; `some` for any other evidence; `none` when nothing was found.
"""

import asyncio
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.document import DocType
from app.db.models.incident import Incident
from app.embeddings.base import EmbeddingProvider
from app.incidents.similar import SIMILAR_DESCRIPTION, semantic_part
from app.retrieval.service import Retriever
from app.retrieval.types import RetrievalFilters

WEIGHTS = {"hazard": 0.35, "activity": 0.35, "semantic": 0.30}
MIN_INCIDENT_SCORE = 0.30
MAX_INCIDENTS = 3
MAX_PROCEDURES = 2
CANDIDATES = 100
EXCERPT_CHARS = 700
PROCEDURE_TYPES = (DocType.PROCEDURE.value, DocType.PERMIT.value, DocType.JSA.value)

EvidenceType = Literal["incident", "chunk"]
Strength = Literal["strong", "some", "none"]


@dataclass(frozen=True)
class EvidenceTarget:
    key: str  # the finding this is for
    hazard: str  # taxonomy codes
    activities: tuple[str, ...]
    query: str  # what to search with: rule name, hazard and activity names


@dataclass(frozen=True)
class IncidentCandidate:
    id: uuid.UUID
    ref: str | None
    title: str
    summary: str | None
    activity_codes: tuple[str, ...]
    hazard_codes: tuple[str, ...]
    incident_date: date | None
    cosine: float | None


@dataclass(frozen=True)
class ScoredIncident:
    candidate: IncidentCandidate
    score: float
    explanation: str
    shares_hazard: bool
    shares_activity: bool


@dataclass(frozen=True)
class EvidenceItem:
    evidence_type: EvidenceType
    title: str
    excerpt: str
    score: float
    explanation: str
    incident_id: uuid.UUID | None = None
    document_id: uuid.UUID | None = None
    chunk_id: uuid.UUID | None = None
    page: int | None = None
    shares_hazard: bool = False
    shares_activity: bool = False


def _names(codes: Sequence[str], names: Mapping[str, str]) -> str:
    return ", ".join(names.get(c, c) for c in codes)


def score_incident(
    target: EvidenceTarget, candidate: IncidentCandidate, names: Mapping[str, str]
) -> ScoredIncident | None:
    shares_hazard = target.hazard in candidate.hazard_codes
    shared = [a for a in target.activities if a in candidate.activity_codes]
    if not shares_hazard and not shared:
        return None
    semantic = semantic_part(candidate.cosine)
    activity_share = len(shared) / len(target.activities) if target.activities else 0.0
    score = (
        WEIGHTS["hazard"] * shares_hazard
        + WEIGHTS["activity"] * activity_share
        + WEIGHTS["semantic"] * semantic
    )
    reasons = []
    if shares_hazard:
        reasons.append(f"same hazard: {names.get(target.hazard, target.hazard)}")
    if shared:
        label = "same activity" if len(shared) == 1 else "same activities"
        reasons.append(f"{label}: {_names(shared, names)}")
    if semantic >= SIMILAR_DESCRIPTION:
        reasons.append("similar description")
    return ScoredIncident(
        candidate, round(score, 4), "; ".join(reasons), shares_hazard, bool(shared)
    )


def rank_incidents(
    target: EvidenceTarget,
    candidates: Sequence[IncidentCandidate],
    names: Mapping[str, str],
    *,
    limit: int = MAX_INCIDENTS,
) -> list[ScoredIncident]:
    scored = [s for c in candidates if (s := score_incident(target, c, names)) is not None]
    kept = [s for s in scored if s.score >= MIN_INCIDENT_SCORE]
    kept.sort(
        key=lambda s: (
            -s.score,
            -(s.candidate.incident_date or date.min).toordinal(),
            s.candidate.ref or "",
        )
    )
    return kept[:limit]


def evidence_strength(items: Sequence[EvidenceItem]) -> Strength:
    if any(i.evidence_type == "incident" and i.shares_hazard and i.shares_activity for i in items):
        return "strong"
    return "some" if items else "none"


def _doc_label(doc_type: str) -> str:
    return "JSA" if doc_type == DocType.JSA.value else doc_type.capitalize()


def _excerpt(text: str | None) -> str:
    text = (text or "").strip()
    return text if len(text) <= EXCERPT_CHARS else text[: EXCERPT_CHARS - 1].rstrip() + "…"


# ------------------------------------------------------------------ database


async def _incident_candidates(
    session: AsyncSession, org_id: uuid.UUID, target: EvidenceTarget, vector: list[float] | None
) -> list[IncidentCandidate]:
    shares = [Incident.hazard_codes.contains([target.hazard])]
    if target.activities:
        shares.append(Incident.activity_codes.overlap(list(target.activities)))
    cosine = (
        (1 - Incident.summary_embedding.cosine_distance(vector)).label("cosine")
        if vector is not None
        else None
    )
    columns = [
        Incident.id,
        Incident.incident_ref,
        Incident.title,
        Incident.summary,
        Incident.activity_codes,
        Incident.hazard_codes,
        Incident.incident_date,
    ]
    query = (
        select(*columns, *([cosine] if cosine is not None else []))
        .where(Incident.org_id == org_id, or_(*shares))
        .order_by(Incident.incident_date.desc().nulls_last(), Incident.id)
        .limit(CANDIDATES)
    )
    rows = (await session.execute(query)).all()
    return [
        IncidentCandidate(
            id=r.id,
            ref=r.incident_ref,
            title=r.title,
            summary=r.summary,
            activity_codes=tuple(r.activity_codes),
            hazard_codes=tuple(r.hazard_codes),
            incident_date=r.incident_date,
            cosine=float(r.cosine) if cosine is not None and r.cosine is not None else None,
        )
        for r in rows
    ]


async def gather_evidence(
    session: AsyncSession,
    org_id: uuid.UUID,
    targets: Sequence[EvidenceTarget],
    *,
    names: Mapping[str, str],
    embedder: EmbeddingProvider | None,
    retriever: Retriever | None,
) -> dict[str, list[EvidenceItem]]:
    """Evidence per target key: incidents first (best first), then procedures.

    Without an embedder, incidents rank on shared codes alone; without a retriever,
    no procedures are looked up. The run records neither as an error: evidence is
    best effort, and the strength says how much was found.
    """
    found: dict[str, list[EvidenceItem]] = {}
    for target in targets:
        vector = await asyncio.to_thread(embedder.embed_query, target.query) if embedder else None
        candidates = await _incident_candidates(session, org_id, target, vector)
        items = [
            EvidenceItem(
                evidence_type="incident",
                incident_id=s.candidate.id,
                title=f"{s.candidate.ref} · {s.candidate.title}"
                if s.candidate.ref
                else s.candidate.title,
                excerpt=_excerpt(s.candidate.summary),
                score=s.score,
                explanation=s.explanation,
                shares_hazard=s.shares_hazard,
                shares_activity=s.shares_activity,
            )
            for s in rank_incidents(target, candidates, names)
        ]
        if retriever is not None:
            result = await retriever.retrieve(
                target.query, RetrievalFilters(doc_types=PROCEDURE_TYPES)
            )
            for chunk in result.chunks[:MAX_PROCEDURES]:
                items.append(
                    EvidenceItem(
                        evidence_type="chunk",
                        document_id=chunk.document_id,
                        chunk_id=chunk.chunk_id,
                        title=chunk.header.splitlines()[0]
                        if chunk.header
                        else chunk.document_title,
                        excerpt=_excerpt(chunk.body),
                        page=chunk.page_start,
                        score=round(chunk.rerank_score or chunk.rrf_score or 0.0, 4),
                        explanation=f"{_doc_label(chunk.doc_type)} found by search for: "
                        f"{target.query}",
                    )
                )
        found[target.key] = items
    return found
