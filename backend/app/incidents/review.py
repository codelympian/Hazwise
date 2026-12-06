"""Reviewer corrections and verification (spec §5.5, ADR-045). Pure logic, no database.

A correction never loses what the extraction said. The corrected field's evidence
becomes `{"source": "reviewer", "original": <extracted value>, "original_evidence":
<its evidence>, ...}`. Correcting the same field again keeps the first original, so
the machine's value is always recoverable. (The extraction rows themselves are never
edited either, so the extraction eval can't be inflated by corrections.)

`review_status` says whether any value came from a reviewer:
- corrected: at least one field was changed by a reviewer;
- verified:  a reviewer confirmed the values as extracted.

Correcting a field resolves the flags on that field; verifying resolves all of them.
Resolved flags are kept in the audit entry's `before`.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.db.models.incident import ReviewStatus
from app.incidents.merge import comparable, json_safe, make_title

# Fields `embedding_text` reads (title = type + activity): a change re-embeds.
REEMBED_FIELDS = frozenset(
    {"summary", "activity", "equipment", "hazard_category", "root_cause"}
    | {"contributing_factors", "incident_type"}
)
TITLE_FIELDS = frozenset({"incident_type", "activity", "incident_ref"})
# Fields the taxonomy codes are matched against (ADR-053): a change recomputes them.
RECODE_FIELDS = frozenset({"activity", "hazard_category", "equipment", "summary"})
# Values that travel with another field rather than being corrected on their own.
COMPANIONS = {"site_id": "site"}


@dataclass(frozen=True)
class ReviewState:
    values: dict[str, Any]  # the incident's current values (MERGE_FIELDS and site_id)
    evidence: dict[str, Any]
    flags: list[dict[str, Any]]
    status: str


@dataclass(frozen=True)
class ReviewOutcome:
    values: dict[str, Any]  # only what changes on the incident
    evidence: dict[str, Any]  # the whole new field_evidence
    flags: list[dict[str, Any]]
    status: str
    before: dict[str, Any]  # for the audit log
    after: dict[str, Any]
    reembed: bool = False
    recode: bool = False


def _differs(current: Any, new: Any) -> bool:
    return bool(comparable(current) != comparable(new))


def correct(
    state: ReviewState, changes: dict[str, Any], *, actor_id: uuid.UUID, at: datetime
) -> ReviewOutcome | None:
    """Apply a reviewer's changes. None if nothing actually changes."""
    changed: dict[str, Any] = {}
    for name, value in changes.items():
        if name in COMPANIONS:
            continue
        companions = [c for c, owner in COMPANIONS.items() if owner == name and c in changes]
        if _differs(state.values.get(name), value) or any(
            state.values.get(c) != changes[c] for c in companions
        ):
            changed[name] = value
            changed.update({c: changes[c] for c in companions})
    if not changed:
        return None

    evidence = dict(state.evidence)
    before: dict[str, Any] = {}
    after: dict[str, Any] = {}
    for name, value in changed.items():
        if name in COMPANIONS:
            continue
        previous = state.evidence.get(name) or {}
        if previous.get("source") == "reviewer":
            original = previous.get("original")
            original_evidence = previous.get("original_evidence")
        else:
            original = json_safe(state.values.get(name))
            original_evidence = previous or None
        evidence[name] = {
            "source": "reviewer",
            "original": original,
            "original_evidence": original_evidence,
            "corrected_by": str(actor_id),
            "corrected_at": at.isoformat(),
        }
        before[name] = json_safe(state.values.get(name))
        after[name] = json_safe(value)

    resolved = [f for f in state.flags if f.get("field") in changed]
    if resolved:
        before["resolved_flags"] = resolved

    values = dict(changed)
    if TITLE_FIELDS & changed.keys():
        values["title"] = make_title({**state.values, **changed})
    return ReviewOutcome(
        values=values,
        evidence=evidence,
        flags=[f for f in state.flags if f not in resolved],
        status=ReviewStatus.CORRECTED.value,
        before=before,
        after=after,
        reembed=bool(REEMBED_FIELDS & changed.keys()),
        recode=bool(RECODE_FIELDS & changed.keys()),
    )


def verify(state: ReviewState, *, actor_id: uuid.UUID, at: datetime) -> ReviewOutcome | None:
    """Confirm the incident's values. None if it's already reviewed with nothing flagged."""
    del actor_id, at  # recorded on the incident and the audit entry by the caller
    reviewer_changed = any(e.get("source") == "reviewer" for e in state.evidence.values())
    status = (ReviewStatus.CORRECTED if reviewer_changed else ReviewStatus.VERIFIED).value
    if state.status == status and not state.flags:
        return None
    return ReviewOutcome(
        values={},
        evidence=state.evidence,
        flags=[],
        status=status,
        before={"review_status": state.status, "flags": state.flags},
        after={"review_status": status},
    )
