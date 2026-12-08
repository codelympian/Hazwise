"""Who may do what to an assessment, and when (spec §7.4 step 8, ADR-060).

One pure module decides; the API turns a refusal into 403/409/422, and the detail
page shows the same answers as permission flags.
"""

import uuid

import pytest

from app.assessments.workflow import (
    LineState,
    edit_refusal,
    permissions,
    residual_problem,
    review_refusal,
    run_refusal,
    sign_off_refusal,
    submit_refusal,
)
from app.core.roles import Role
from app.db.models.assessment import JobAssessment
from app.db.repositories.base import OrgContext

ORG = uuid.uuid4()
AUTHOR = OrgContext(ORG, uuid.uuid4(), Role.ENGINEER)
OTHER_ENGINEER = OrgContext(ORG, uuid.uuid4(), Role.ENGINEER)
REVIEWER = OrgContext(ORG, uuid.uuid4(), Role.REVIEWER)
ADMIN = OrgContext(ORG, uuid.uuid4(), Role.ADMIN)
READY = [LineState(mapped=True, confirmed=True)]


def _assessment(
    status: str = "draft", run: str = "idle", author: OrgContext = AUTHOR
) -> JobAssessment:
    return JobAssessment(org_id=ORG, created_by=author.user_id, status=status, run_status=run)


def _code(refusal: object) -> int | None:
    return getattr(refusal, "status", None)


def test_the_author_or_an_admin_edits_a_draft() -> None:
    draft = _assessment()
    assert edit_refusal(draft, AUTHOR) is None
    assert edit_refusal(draft, ADMIN) is None
    assert _code(edit_refusal(draft, OTHER_ENGINEER)) == 403
    assert _code(edit_refusal(draft, REVIEWER)) == 403


@pytest.mark.parametrize(
    ("status", "run"),
    [("in_review", "done"), ("reviewed", "done"), ("draft", "queued"), ("draft", "running")],
)
def test_nothing_changes_once_submitted_or_while_a_run_is_going(status: str, run: str) -> None:
    assert _code(edit_refusal(_assessment(status, run), AUTHOR)) == 409


def test_a_run_needs_a_confirmed_activity_and_no_unconfirmed_mapping() -> None:
    draft = _assessment()
    assert run_refusal(draft, AUTHOR, READY) is None
    assert run_refusal(draft, AUTHOR, [*READY, LineState(mapped=False, confirmed=False)]) is None
    assert _code(run_refusal(draft, AUTHOR, [])) == 422
    assert _code(run_refusal(draft, AUTHOR, [LineState(mapped=False, confirmed=False)])) == 422
    unconfirmed = run_refusal(draft, AUTHOR, [*READY, LineState(mapped=True, confirmed=False)])
    assert _code(unconfirmed) == 422 and "1 activity" in unconfirmed.detail  # type: ignore[union-attr]
    assert _code(run_refusal(draft, OTHER_ENGINEER, READY)) == 403


@pytest.mark.parametrize(("run", "allowed"), [("done", True), ("idle", False), ("failed", False)])
def test_submitting_needs_a_finished_run(run: str, allowed: bool) -> None:
    refusal = submit_refusal(_assessment(run=run), AUTHOR)
    assert (refusal is None) is allowed
    if not allowed:
        assert _code(refusal) == 422


def test_four_eyes_a_reviewer_who_did_not_write_it_reviews() -> None:
    waiting = _assessment("in_review", "done")
    assert review_refusal(waiting, REVIEWER) is None
    assert review_refusal(waiting, ADMIN) is None
    assert _code(review_refusal(waiting, OTHER_ENGINEER)) == 403  # wrong role
    own = _assessment("in_review", "done", author=REVIEWER)
    refusal = review_refusal(own, REVIEWER)
    assert _code(refusal) == 403 and "someone else" in refusal.detail  # type: ignore[union-attr]
    assert _code(review_refusal(_assessment("draft", "done"), REVIEWER)) == 409


def test_sign_off_needs_every_finding_decided() -> None:
    waiting = _assessment("in_review", "done")
    assert sign_off_refusal(waiting, REVIEWER, pending=0) is None
    refusal = sign_off_refusal(waiting, REVIEWER, pending=2)
    assert _code(refusal) == 422 and "2 findings" in refusal.detail  # type: ignore[union-attr]
    own = _assessment("in_review", "done", author=REVIEWER)
    assert _code(sign_off_refusal(own, REVIEWER, pending=0)) == 403


@pytest.mark.parametrize(
    ("inherent", "residual", "reason", "problem"),
    [
        ((4, 3), (2, 3), "Barriers fitted", None),
        ((4, 3), (4, 3), "Confirmed as is", None),
        ((4, 3), (5, 3), "x", "higher"),
        ((4, 3), (4, 4), "x", "higher"),
        ((4, 3), (2, 2), "", "reason"),
        ((4, 3), (2, 2), "   ", "reason"),
        ((4, 3), (2, None), "x", "both"),
        (None, (1, 1), "x", "scored"),
    ],
)
def test_residual_risk_is_only_ever_lowered_with_a_reason(
    inherent: tuple[int, int] | None,
    residual: tuple[int | None, int | None],
    reason: str,
    problem: str | None,
) -> None:
    found = residual_problem(inherent, residual[0], residual[1], reason)
    if problem is None:
        assert found is None
    else:
        assert found is not None and problem in found


def test_permissions_mirror_the_refusals() -> None:
    draft = _assessment(run="done")
    assert permissions(draft, AUTHOR, READY, pending=0) == {
        "can_edit": True,
        "can_run": True,
        "can_submit": True,
        "can_review": False,
        "can_sign_off": False,
    }
    waiting = _assessment("in_review", "done")
    assert permissions(waiting, REVIEWER, READY, pending=1) == {
        "can_edit": False,
        "can_run": False,
        "can_submit": False,
        "can_review": True,
        "can_sign_off": False,
    }
