"""Similar incidents (spec §7.5, ADR-043): structured overlap plus semantic similarity.

Every number and every explanation is computed from the stored data; the LLM is not
involved. Score (0 to 1):

    0.20 same activity       0.15 same hazard category   0.10 same equipment
    0.05 same incident type  0.10 shared contributing factors (overlap ratio)
    0.40 semantic similarity of the summary embeddings, rescaled

When the activity (or hazard category) text differs, shared taxonomy codes earn part of
its weight, in proportion to the overlap (ADR-053): "Hot work" and "Simultaneous
operations (hot work and fuel transfer)" share hot_work, so half the activity weight.
A log row with no hazard category can still share a hazard found in its summary. The
weights don't change, so MIN_SCORE keeps its meaning.

The embedding model gives unrelated incident pairs a cosine around 0.69 (median on the
synthetic corpus; incidents with the same activity: 0.85), so the raw cosine is
rescaled to make 0.60 → 0 and 0.95 → 1. Matches under MIN_SCORE aren't shown: an
incident that shares nothing and reads differently isn't "similar".
"""

import re
import uuid
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import func, or_, select, union
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.incident import Incident
from app.db.models.risk import Activity, Hazard
from app.incidents.merge import TYPE_LABELS

WEIGHTS = {
    "activity": 0.20,
    "hazard_category": 0.15,
    "equipment": 0.10,
    "incident_type": 0.05,
    "contributing_factors": 0.10,
    "semantic": 0.40,
}
COSINE_FLOOR, COSINE_CEILING = 0.60, 0.95
SIMILAR_DESCRIPTION = 0.5  # semantic part from which "similar description" is a reason
MIN_SCORE = 0.30
DEFAULT_LIMIT = 5
MAX_LIMIT = 20
CANDIDATES = 100  # per candidate source, before ranking

_LABELS = {
    "activity": "same activity",
    "hazard_category": "same hazard",
    "equipment": "same equipment",
    "incident_type": "same type",
}
_SPACE = re.compile(r"\s+")
# Readable type names for explanations ("same type: Near miss"); titles say "Incident".
_TYPE_NAMES = {**TYPE_LABELS, "other": "Other"}


def _key(value: str | None) -> str | None:
    if value is None:
        return None
    key = _SPACE.sub(" ", value).strip().casefold()
    return key or None


@dataclass(frozen=True)
class IncidentFacts:
    """What matching reads from an incident (and shows for a match)."""

    id: uuid.UUID
    incident_ref: str | None
    title: str
    incident_date: date | None
    site: str | None
    activity: str | None
    hazard_category: str | None
    equipment: str | None
    incident_type: str | None
    contributing_factors: list[str]
    review_status: str
    cosine: float | None = None  # similarity to the target; None for the target itself
    activity_codes: tuple[str, ...] = ()
    hazard_codes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Match:
    incident: IncidentFacts
    score: float
    components: dict[str, float] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)


def semantic_part(cosine: float | None) -> float:
    if cosine is None:
        return 0.0
    scaled = (cosine - COSINE_FLOOR) / (COSINE_CEILING - COSINE_FLOOR)
    return min(1.0, max(0.0, scaled))


_CODE_PARTS = {"activity": "activity_codes", "hazard_category": "hazard_codes"}
_CODE_LABELS = {"activity": "shared activity", "hazard_category": "shared hazard"}


def score_match(
    target: IncidentFacts, other: IncidentFacts, names: Mapping[str, str] | None = None
) -> Match:
    """`names` maps taxonomy codes to their names for the explanation."""
    components: dict[str, float] = {}
    reasons: list[str] = []
    for name, label in _LABELS.items():
        mine, theirs = getattr(target, name), getattr(other, name)
        if _key(mine) is not None and _key(mine) == _key(theirs):
            components[name] = WEIGHTS[name]
            shown = _TYPE_NAMES.get(theirs, theirs) if name == "incident_type" else theirs
            reasons.append(f"{label}: {shown.strip()}")
        elif name in _CODE_PARTS:
            codes = _CODE_PARTS[name]
            mine_codes, their_codes = set(getattr(target, codes)), set(getattr(other, codes))
            shared = sorted(mine_codes & their_codes)
            if shared:
                ratio = len(shared) / len(mine_codes | their_codes)
                components[codes] = WEIGHTS[name] * ratio
                shown = ", ".join((names or {}).get(c, c) for c in shared)
                reasons.append(f"{_CODE_LABELS[name]}: {shown}")

    target_factors = {_key(f) for f in target.contributing_factors} - {None}
    other_factors = {_key(f): f for f in other.contributing_factors if _key(f)}
    shared = [other_factors[k] for k in other_factors if k in target_factors]
    if shared:
        union_size = len(target_factors | set(other_factors))
        components["contributing_factors"] = WEIGHTS["contributing_factors"] * (
            len(shared) / union_size
        )
        reasons.append(f"shared factors: {', '.join(shared)}")

    semantic = semantic_part(other.cosine)
    if semantic > 0:
        components["semantic"] = WEIGHTS["semantic"] * semantic
    if semantic >= SIMILAR_DESCRIPTION:
        reasons.append("similar description")
    return Match(other, round(sum(components.values()), 4), components, reasons)


def rank_similar(
    target: IncidentFacts,
    candidates: list[IncidentFacts],
    *,
    limit: int = DEFAULT_LIMIT,
    names: Mapping[str, str] | None = None,
) -> list[Match]:
    matches = [score_match(target, c, names) for c in candidates if c.id != target.id]
    matches = [m for m in matches if m.score >= MIN_SCORE]
    # Deterministic order: score, then most recent, then reference.
    matches.sort(
        key=lambda m: (
            -m.score,
            -(m.incident.incident_date or date.min).toordinal(),
            m.incident.incident_ref or "",
        )
    )
    return matches[:limit]


def aggregate_statements(matches: list[Match]) -> list[str]:
    """Counts over the matches ("2 of 3 involved time pressure"), at least two each."""
    n = len(matches)
    statements: list[str] = []
    for name, phrase in (
        ("activity", "were during the same activity"),
        ("hazard_category", "had the same hazard"),
        ("equipment", "involved the same equipment"),
    ):
        sharing = [m.incident for m in matches if name in m.components]
        if len(sharing) >= 2:
            value = getattr(sharing[0], name).strip()
            statements.append(f"{len(sharing)} of {n} {phrase}: {value}")

    counts: Counter[str] = Counter()
    shown: dict[str, str] = {}
    for m in matches:
        for key, original in {_key(f): f for f in m.incident.contributing_factors}.items():
            if key is None:
                continue
            counts[key] += 1
            shown.setdefault(key, original)
    for key, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        if count >= 2:
            statements.append(f"{count} of {n} involved {shown[key].lower()}")
    return statements


# ---------------------------------------------------------------- database

_FACT_COLUMNS = (
    Incident.id,
    Incident.incident_ref,
    Incident.title,
    Incident.incident_date,
    Incident.site,
    Incident.activity,
    Incident.hazard_category,
    Incident.equipment,
    Incident.incident_type,
    Incident.contributing_factors,
    Incident.review_status,
    Incident.activity_codes,
    Incident.hazard_codes,
)


def _facts(row: Any, cosine: float | None) -> IncidentFacts:
    return IncidentFacts(
        id=row.id,
        incident_ref=row.incident_ref,
        title=row.title,
        incident_date=row.incident_date,
        site=row.site,
        activity=row.activity,
        hazard_category=row.hazard_category,
        equipment=row.equipment,
        incident_type=row.incident_type,
        contributing_factors=list(row.contributing_factors or []),
        review_status=row.review_status,
        cosine=cosine,
        activity_codes=tuple(row.activity_codes or ()),
        hazard_codes=tuple(row.hazard_codes or ()),
    )


async def _code_names(
    session: AsyncSession,
    org_id: uuid.UUID,
    candidates: list[IncidentFacts],
    target: IncidentFacts,
) -> dict[str, str]:
    """Names of the codes the target shares, for the explanations (one query each)."""
    activity = set(target.activity_codes) & {c for i in candidates for c in i.activity_codes}
    hazard = set(target.hazard_codes) & {c for i in candidates for c in i.hazard_codes}
    names: dict[str, str] = {}
    for model, codes in ((Activity, activity), (Hazard, hazard)):
        if codes:
            rows = await session.execute(
                select(model.code, model.name).where(model.org_id == org_id, model.code.in_(codes))
            )
            names.update({r.code: r.name for r in rows})
    return names


@dataclass(frozen=True)
class SimilarResult:
    target: IncidentFacts
    matches: list[Match]
    statements: list[str]


async def find_similar(
    session: AsyncSession, org_id: uuid.UUID, incident_id: uuid.UUID, *, limit: int = DEFAULT_LIMIT
) -> SimilarResult | None:
    """Similar incidents in the same org, or None if the incident isn't in this org.

    One bounded query gathers candidates: the nearest by embedding, plus any sharing
    the activity, hazard, equipment or a taxonomy code (they may read differently).
    Ranking happens in Python, where the explanation is built with the score.
    """
    target_row = (
        await session.execute(
            select(*_FACT_COLUMNS, Incident.summary_embedding).where(
                Incident.id == incident_id, Incident.org_id == org_id
            )
        )
    ).one_or_none()
    if target_row is None:
        return None
    target = _facts(target_row, None)
    vector = target_row.summary_embedding
    in_org = (Incident.org_id == org_id, Incident.id != incident_id)

    structured = [
        func.lower(func.btrim(column)) == key
        for column, key in (
            (Incident.activity, _key(target.activity)),
            (Incident.hazard_category, _key(target.hazard_category)),
            (Incident.equipment, _key(target.equipment)),
        )
        if key is not None
    ]
    # Shared taxonomy codes: `&&` (overlap) is served by the GIN indexes (ADR-051).
    if target.activity_codes:
        structured.append(Incident.activity_codes.overlap(list(target.activity_codes)))
    if target.hazard_codes:
        structured.append(Incident.hazard_codes.overlap(list(target.hazard_codes)))
    sources = []
    if structured:
        sources.append(select(Incident.id).where(*in_org, or_(*structured)).limit(CANDIDATES))
    if vector is not None:
        distance = Incident.summary_embedding.cosine_distance(vector)
        sources.append(
            select(Incident.id)
            .where(*in_org, Incident.summary_embedding.is_not(None))
            .order_by(distance)
            .limit(CANDIDATES)
        )
    if not sources:
        return SimilarResult(target, [], [])

    cosine = (
        (1 - Incident.summary_embedding.cosine_distance(vector)).label("cosine")
        if vector is not None
        else None
    )
    columns = (*_FACT_COLUMNS, cosine) if cosine is not None else _FACT_COLUMNS
    candidate_ids = (
        union(*[s.subquery().select() for s in sources]) if len(sources) > 1 else sources[0]
    )
    rows = (
        await session.execute(
            select(*columns).where(Incident.org_id == org_id, Incident.id.in_(candidate_ids))
        )
    ).all()
    candidates = [
        _facts(r, float(r.cosine) if cosine is not None and r.cosine is not None else None)
        for r in rows
    ]
    names = await _code_names(session, org_id, candidates, target)
    matches = rank_similar(target, candidates, limit=min(max(limit, 1), MAX_LIMIT), names=names)
    return SimilarResult(target, matches, aggregate_statements(matches))
