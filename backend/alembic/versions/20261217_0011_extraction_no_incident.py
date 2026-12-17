"""incident_extractions.status 'no_incident': the model found no single incident.

ADR-082. A document typed as a report can hold several incidents (a published volume)
or none. The extraction then comes back with no reference, date, type or summary, and
storing it used to create a blank incident titled "Incident". Such an extraction is now
kept, as produced, with status 'no_incident' and no incident.

Two CHECK constraints are replaced, each in one transaction (drop, then add):
- status_valid accepts 'no_incident'.
- outcome_consistent gains an arm: 'no_incident' keeps its validated output (the audit
  trail) and points at no incident.

Adding a CHECK scans the table under an ACCESS EXCLUSIVE lock. incident_extractions
has one row per extraction attempt (hundreds, not millions), and deploys stop the
stack, so the scan is instant and NOT VALID would buy nothing. Existing rows are all
'succeeded' or 'failed', which both constraints still accept: nothing to backfill.

The previous app version never writes 'no_incident' and doesn't read the status
values it doesn't know, so it runs against the new schema. The downgrade turns
'no_incident' rows into 'succeeded' (they have a validated output, which the old
constraint requires) before restoring the old constraints. The old code then treats
them as done and doesn't extract those documents again; nothing is deleted.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-17 10:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "incident_extractions"
_STATUS = "ck_incident_extractions_status_valid"
_OUTCOME = "ck_incident_extractions_outcome_consistent"
_OLD_OUTCOME = (
    "(status = 'succeeded' AND validated_output IS NOT NULL) OR "
    "(status = 'failed' AND validated_output IS NULL AND error IS NOT NULL)"
)
_NEW_OUTCOME = (
    f"{_OLD_OUTCOME} OR "
    "(status = 'no_incident' AND validated_output IS NOT NULL AND incident_id IS NULL)"
)


def _replace(status_values: str, outcome: str) -> None:
    # op.f(): the names are already final, so the naming convention doesn't prefix them again.
    op.drop_constraint(op.f(_STATUS), _TABLE, type_="check")
    op.drop_constraint(op.f(_OUTCOME), _TABLE, type_="check")
    op.create_check_constraint(op.f(_STATUS), _TABLE, f"status IN ({status_values})")
    op.create_check_constraint(op.f(_OUTCOME), _TABLE, outcome)


def upgrade() -> None:
    _replace("'succeeded', 'failed', 'no_incident'", _NEW_OUTCOME)


def downgrade() -> None:
    op.execute(f"UPDATE {_TABLE} SET status = 'succeeded' WHERE status = 'no_incident'")
    _replace("'succeeded', 'failed'", _OLD_OUTCOME)
