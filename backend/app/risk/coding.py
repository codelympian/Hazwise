"""Incident codes in the database (ADR-051, ADR-053).

Codes are derived from an incident's current values and its org's taxonomy, so they're
recomputed whenever either changes: on rebuild, on a reviewer's correction, and by
`recode_incidents` (`make recode`, and `make seed` after a taxonomy change).

Idempotency (backend-design:idempotency-and-side-effects). Running a recode twice gives
the same codes, and a row is written only when its codes change: `updated_at` is the
version a reviewer's save is checked against (409 on a stale view), so a needless write
would refuse their edit. The recode locks the rows it reads (FOR UPDATE), so it can't
overwrite codes that a reviewer's correction is computing at the same moment.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Activity, Hazard, Incident, Organization
from app.logging_config import get_logger
from app.risk.codes import IncidentCoder, IncidentText

_log = get_logger("app.risk")


async def load_coder(session: AsyncSession, org_id: uuid.UUID) -> IncidentCoder:
    """The org's taxonomy as a matcher. An org without one gets no codes."""
    activities = await session.execute(
        select(Activity.code, Activity.name, Activity.synonyms).where(Activity.org_id == org_id)
    )
    hazards = await session.execute(
        select(Hazard.code, Hazard.name, Hazard.synonyms).where(Hazard.org_id == org_id)
    )
    return IncidentCoder(
        [(r.code, r.name, r.synonyms) for r in activities],
        [(r.code, r.name, r.synonyms) for r in hazards],
    )


def apply_codes(incident: Incident, coder: IncidentCoder) -> bool:
    """Set the incident's codes from its current values. True if they changed."""
    codes = coder.code(
        IncidentText(
            incident.activity, incident.hazard_category, incident.equipment, incident.summary
        )
    )
    current = (list(incident.activity_codes or []), list(incident.hazard_codes or []))
    if current == (codes.activity_codes, codes.hazard_codes):
        return False
    incident.activity_codes = codes.activity_codes
    incident.hazard_codes = codes.hazard_codes
    return True


async def recode_incidents(session: AsyncSession, *, org_id: uuid.UUID | None = None) -> int:
    """Recompute every incident's codes (one org, or all). Returns how many changed.
    The caller commits."""
    org_ids = (
        [org_id]
        if org_id is not None
        else list((await session.execute(select(Organization.id))).scalars())
    )
    changed = 0
    for org in org_ids:
        coder = await load_coder(session, org)
        incidents = (
            await session.execute(select(Incident).where(Incident.org_id == org).with_for_update())
        ).scalars()
        org_changed = sum(apply_codes(incident, coder) for incident in incidents)
        await session.flush()
        if org_changed:
            _log.info("incidents_recoded", org_id=str(org), changed=org_changed)
        changed += org_changed
    return changed
