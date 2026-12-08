"""Who may do what to an assessment, and when (spec §7.4 step 8, ADR-060).

    draft ──submit──▶ in_review ──sign off──▶ reviewed

- **Draft:** its author (or an admin) edits it, maps activities and runs the analysis,
  as often as needed, then submits it. Nothing changes while a run is queued or running.
- **In review:** a reviewer or admin who isn't the author accepts, edits or rejects
  each finding, then signs off once every finding has a decision.
- **Reviewed:** read-only.

Each check returns None (allowed) or a `Refusal` carrying the HTTP status: 403 for who
you are, 409 for the state the assessment is in, 422 for what's missing. The API
raises it; the detail page shows the same answers as permission flags, so the buttons
offered and the rules enforced can't drift apart.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from app.core.roles import Role
from app.db.models.assessment import AssessmentStatus, JobAssessment, RunStatus
from app.db.repositories.base import OrgContext

REVIEW_ROLES = (Role.REVIEWER, Role.ADMIN)


@dataclass(frozen=True)
class Refusal:
    status: int
    detail: str


@dataclass(frozen=True)
class LineState:
    mapped: bool
    confirmed: bool


def _is_author(a: JobAssessment, ctx: OrgContext) -> bool:
    return a.created_by == ctx.user_id or ctx.role == Role.ADMIN


def _plural(n: int, word: str) -> str:
    return (
        f"{n} {word}"
        if n == 1
        else f"{n} {word}s"
        if not word.endswith("y")
        else f"{n} {word[:-1]}ies"
    )


def edit_refusal(a: JobAssessment, ctx: OrgContext) -> Refusal | None:
    if not _is_author(a, ctx):
        return Refusal(
            403, "Only the person who created this assessment, or an admin, can change it."
        )
    if a.status != AssessmentStatus.DRAFT.value:
        return Refusal(409, "This assessment has been submitted for review, so it can't change.")
    if a.run_status in (RunStatus.QUEUED.value, RunStatus.RUNNING.value):
        return Refusal(409, "An analysis is running. Wait for it to finish, then try again.")
    return None


def run_refusal(a: JobAssessment, ctx: OrgContext, lines: Sequence[LineState]) -> Refusal | None:
    if refusal := edit_refusal(a, ctx):
        return refusal
    unconfirmed = sum(1 for line in lines if line.mapped and not line.confirmed)
    if unconfirmed:
        return Refusal(
            422, f"Confirm the mapping of {_plural(unconfirmed, 'activity')} before running."
        )
    if not any(line.mapped and line.confirmed for line in lines):
        return Refusal(422, "Add at least one activity that maps to the taxonomy, and confirm it.")
    return None


def submit_refusal(a: JobAssessment, ctx: OrgContext) -> Refusal | None:
    if refusal := edit_refusal(a, ctx):
        return refusal
    if a.run_status != RunStatus.DONE.value:
        return Refusal(422, "Run the analysis before submitting the assessment for review.")
    return None


def review_refusal(a: JobAssessment, ctx: OrgContext) -> Refusal | None:
    if ctx.role not in REVIEW_ROLES:
        return Refusal(403, "Only a reviewer or an admin can review an assessment.")
    if a.created_by == ctx.user_id:
        return Refusal(403, "You created this assessment, so someone else must review it.")
    if a.status != AssessmentStatus.IN_REVIEW.value:
        return Refusal(409, "This assessment isn't waiting for review.")
    return None


def sign_off_refusal(a: JobAssessment, ctx: OrgContext, *, pending: int) -> Refusal | None:
    if refusal := review_refusal(a, ctx):
        return refusal
    if pending:
        return Refusal(422, f"{_plural(pending, 'finding')} still need a decision.")
    return None


def residual_problem(
    inherent: tuple[int, int] | None,
    severity: int | None,
    likelihood: int | None,
    reason: str | None,
) -> str | None:
    """Residual risk (§7.3): set by a reviewer, both values at once, with a reason, never
    above the inherent risk. The database checks the same (ADR-062); this gives a clear
    message first."""
    if inherent is None:
        return "Only a scored finding has a residual risk."
    if (severity is None) != (likelihood is None):
        return "Set both residual severity and likelihood."
    if severity is None or likelihood is None:
        return None
    if severity > inherent[0] or likelihood > inherent[1]:
        return "Residual risk can't be higher than the inherent risk."
    if not (reason or "").strip():
        return "Give a reason for the residual risk."
    return None


def permissions(
    a: JobAssessment, ctx: OrgContext, lines: Sequence[LineState], *, pending: int
) -> dict[str, bool]:
    return {
        "can_edit": edit_refusal(a, ctx) is None,
        "can_run": run_refusal(a, ctx, lines) is None,
        "can_submit": submit_refusal(a, ctx) is None,
        "can_review": review_refusal(a, ctx) is None,
        "can_sign_off": sign_off_refusal(a, ctx, pending=pending) is None,
    }
