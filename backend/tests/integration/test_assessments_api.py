"""Job risk assessments API end to end (spec §7.4, ADR-058 to ADR-063).

The worker job runs in-process with the mock LLM, as in CI. Each test names the rule
it guards: who may act (403), in which state (409), on what's missing (422), and that
another org sees nothing (404).
"""

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import AuditLog, JobAssessment
from app.llm.base import LLMRequest, StreamEvent
from app.llm.mock import MockProvider
from app.risk.seeding import backfill_risk_knowledge
from app.seed import seed_orgs
from app.worker.assess import analyse_assessment
from tests.fakes import Scripted
from tests.helpers import FakeQueue, login, set_technical_details

PASSWORD = get_settings().demo_password
ADMIN = "admin@kestrel.example"
REVIEWER = "reviewer@kestrel.example"
ENGINEER = "engineer@kestrel.example"
ORG_B_ADMIN = "admin@harrow.example"
AT = "2026-12-08T08:00:00Z"
LATER = "2026-12-08T12:00:00Z"


@pytest.fixture(autouse=True)
async def _knowledge(session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    await seed_orgs(session, PASSWORD)
    await backfill_risk_knowledge(session)
    await session.commit()
    monkeypatch.setattr("app.api.assessments.get_llm_provider", MockProvider)


class Client:
    """The API as one signed-in user."""

    def __init__(self, http: AsyncClient, csrf: str) -> None:
        self.http, self.csrf = http, csrf

    async def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Response:
        return await self.http.request(method, path, json=body, headers={"X-CSRF-Token": self.csrf})


async def _as(client: AsyncClient, email: str) -> Client:
    return Client(client, await login(client, email, PASSWORD))


def _ok(response: Response, code: int = 200) -> dict[str, Any]:
    assert response.status_code == code, response.text
    data: dict[str, Any] = response.json()
    return data


LINES = [
    {"raw_text": "Hot work", "zone": "Tank farm", "start_time": AT, "end_time": LATER},
    {"raw_text": "Fuel transfer", "zone": "tank farm", "start_time": AT, "end_time": LATER},
    {"raw_text": "Paint the handrail"},
]


async def _draft(api: Client, **overrides: Any) -> dict[str, Any]:
    body = {"title": "Valve change on line 4", "description": "Replace a valve.", **overrides}
    return _ok(await api.call("POST", "/assessments", body), 201)


async def _mapped(api: Client, **overrides: Any) -> dict[str, Any]:
    """A draft with two mapped, confirmed lines and one outside the taxonomy."""
    draft = await _draft(api, **overrides)
    mapped = _ok(
        await api.call(
            "PUT",
            f"/assessments/{draft['id']}/activities",
            {"expected_version": draft["version"], "activities": LINES},
        )
    )
    confirmed = [
        {**line, "activity_code": a["activity"]["code"], "confirmed": True}
        if a["activity"]
        else line
        for line, a in zip(LINES, mapped["activities"], strict=True)
    ]
    return _ok(
        await api.call(
            "PUT",
            f"/assessments/{draft['id']}/activities",
            {"expected_version": mapped["version"], "activities": confirmed},
        )
    )


async def _analysed(api: Client, queue: FakeQueue, **overrides: Any) -> dict[str, Any]:
    draft = await _mapped(api, **overrides)
    queued = _ok(
        await api.call(
            "POST", f"/assessments/{draft['id']}/run", {"expected_version": draft["version"]}
        ),
        202,
    )
    assert queued["run_status"] == "queued" and queue.analysis_jobs == [uuid.UUID(draft["id"])]
    ctx: dict[str, Any] = {"llm": MockProvider(), "embedder": None}
    assert await analyse_assessment(ctx, draft["id"]) == "done"
    return _ok(await api.call("GET", f"/assessments/{draft['id']}"))


async def _submitted(api: Client, queue: FakeQueue) -> dict[str, Any]:
    done = await _analysed(api, queue)
    return _ok(
        await api.call(
            "POST", f"/assessments/{done['id']}/submit", {"expected_version": done["version"]}
        )
    )


async def _audits(session: AsyncSession, action: str) -> list[AuditLog]:
    session.expire_all()
    rows = await session.execute(select(AuditLog).where(AuditLog.action == action))
    return list(rows.scalars())


# ------------------------------------------------------------------ the whole flow


async def test_engineer_runs_and_a_reviewer_reviews_and_signs_off(
    client: AsyncClient, queue: FakeQueue, session: AsyncSession
) -> None:
    engineer = await _as(client, ENGINEER)
    draft = await _mapped(engineer)
    methods = [(a["activity"] or {}).get("code") for a in draft["activities"]]
    assert methods == ["hot_work", "fuel_transfer", None]
    assert [a["mapping_method"] for a in draft["activities"]] == ["exact", "exact", None]
    assert draft["permissions"]["can_run"] and not draft["permissions"]["can_review"]

    submitted = await _submitted(engineer, queue)
    assert submitted["status"] == "in_review" and not submitted["permissions"]["can_edit"]
    findings = submitted["findings"]
    top = findings[0]
    assert top["rule_code"] == "R-HW-FUEL-01" and top["inherent"]["level"] == "High"
    assert any(f["source"] == "ai_suggested" for f in findings)
    assert submitted["pending_count"] == len(findings)

    reviewer = await _as(client, REVIEWER)
    view = _ok(await reviewer.call("GET", f"/assessments/{submitted['id']}"))
    assert view["permissions"]["can_review"] and not view["permissions"]["can_sign_off"]
    version = view["version"]
    for finding in findings:
        if finding["id"] == top["id"]:
            body = {
                "decision": "edit",
                "residual_severity": 5,
                "residual_likelihood": 1,
                "residual_reason": "Transfer rescheduled to the night shift.",
            }
        elif finding["source"] == "ai_suggested":
            body = {"decision": "reject", "note": "Not relevant to this job."}
        else:
            body = {"decision": "accept"}
        view = _ok(
            await reviewer.call(
                "PATCH",
                f"/assessments/{submitted['id']}/findings/{finding['id']}",
                {"expected_version": version, **body},
            )
        )
        version = view["version"]

    edited = next(f for f in view["findings"] if f["id"] == top["id"])
    assert edited["review_status"] == "edited"
    assert edited["residual"] == {"severity": 5, "likelihood": 1, "score": 5, "level": "Medium"}
    assert edited["reviewed_by"]["full_name"] == "Ravi Menon (demo)"
    assert view["pending_count"] == 0 and view["permissions"]["can_sign_off"]

    signed = _ok(
        await reviewer.call(
            "POST",
            f"/assessments/{submitted['id']}/sign-off",
            {"expected_version": version, "note": "OK to proceed with the night transfer."},
        )
    )
    assert signed["status"] == "reviewed" and signed["reviewer"]["full_name"] == "Ravi Menon (demo)"
    assert not any(signed["permissions"].values())

    # The audit log names the reviewer and what changed.
    reviewed = await _audits(session, "assessment.finding_reviewed")
    assert len(reviewed) == len(findings)
    entry = next(a for a in reviewed if a.entity_id == uuid.UUID(top["id"]))
    assert entry.after is not None and entry.before is not None
    assert entry.after["residual_severity"] == 5 and entry.before["review_status"] == "pending"
    reviewer_id = entry.actor_id
    [sign_off] = await _audits(session, "assessment.signed_off")
    signer_id = sign_off.actor_id
    [created] = [
        a
        for a in await _audits(session, "assessment.created")
        if a.entity_id == uuid.UUID(submitted["id"])
    ]
    assert signer_id == reviewer_id != created.actor_id

    # The same trail is in the response, newest first, with names, for the UI.
    history = signed["history"]
    actions = [event["action"] for event in history]
    assert actions[0] == "assessment.signed_off" and actions[-1] == "assessment.created"
    assert actions.count("assessment.finding_reviewed") == len(findings)
    assert {"assessment.run_requested", "assessment.submitted"} <= set(actions)
    edit_event = next(e for e in history if e["finding_id"] == top["id"])
    assert edit_event["actor"]["full_name"] == "Ravi Menon (demo)"
    assert edit_event["changes"]["review_status"] == "edited"
    assert history[0]["changes"]["note"] == "OK to proceed with the night transfer."
    stamps = [event["created_at"] for event in history]
    assert stamps == sorted(stamps, reverse=True)


async def test_history_is_only_this_assessments_trail(client: AsyncClient) -> None:
    engineer = await _as(client, ENGINEER)
    first, second = await _draft(engineer), await _draft(engineer, title="Another job")
    edited = _ok(
        await engineer.call(
            "PATCH", f"/assessments/{second['id']}", {"expected_version": 1, "site": "Jetty 2"}
        )
    )
    assert [e["action"] for e in edited["history"]] == [
        "assessment.updated",
        "assessment.created",
    ]
    view = _ok(await engineer.call("GET", f"/assessments/{first['id']}"))
    assert [e["action"] for e in view["history"]] == ["assessment.created"]
    assert view["history"][0]["finding_id"] is None


# ------------------------------------------------------------------ who may act


async def test_four_eyes_the_author_never_reviews_their_own_assessment(
    client: AsyncClient, queue: FakeQueue
) -> None:
    reviewer = await _as(client, REVIEWER)
    own = await _submitted(reviewer, queue)
    finding = own["findings"][0]["id"]
    refused = await reviewer.call(
        "PATCH",
        f"/assessments/{own['id']}/findings/{finding}",
        {"expected_version": own["version"], "decision": "accept"},
    )
    assert refused.status_code == 403 and "someone else" in refused.json()["detail"]
    sign_off = await reviewer.call(
        "POST", f"/assessments/{own['id']}/sign-off", {"expected_version": own["version"]}
    )
    assert sign_off.status_code == 403

    admin = await _as(client, ADMIN)  # an admin who didn't write it may review
    accepted = await admin.call(
        "PATCH",
        f"/assessments/{own['id']}/findings/{finding}",
        {"expected_version": own["version"], "decision": "accept"},
    )
    assert accepted.status_code == 200


async def test_engineers_cannot_review_and_others_cannot_edit_a_draft(
    client: AsyncClient, queue: FakeQueue
) -> None:
    engineer = await _as(client, ENGINEER)
    submitted = await _submitted(engineer, queue)
    finding = submitted["findings"][0]["id"]
    refused = await engineer.call(
        "PATCH",
        f"/assessments/{submitted['id']}/findings/{finding}",
        {"expected_version": submitted["version"], "decision": "accept"},
    )
    assert refused.status_code == 403

    draft = await _draft(engineer)
    reviewer = await _as(client, REVIEWER)
    edit = await reviewer.call(
        "PATCH", f"/assessments/{draft['id']}", {"expected_version": 1, "title": "Mine now"}
    )
    assert edit.status_code == 403


async def test_another_org_sees_nothing(client: AsyncClient, queue: FakeQueue) -> None:
    engineer = await _as(client, ENGINEER)
    ours = await _analysed(engineer, queue)
    finding = ours["findings"][0]["id"]

    other = await _as(client, ORG_B_ADMIN)
    assert (await other.call("GET", f"/assessments/{ours['id']}")).status_code == 404
    assert _ok(await other.call("GET", "/assessments"))["total"] == 0
    attempts: list[tuple[str, str, dict[str, Any]]] = [
        ("PATCH", f"/assessments/{ours['id']}", {"expected_version": 1, "title": "x"}),
        ("PUT", f"/assessments/{ours['id']}/activities", {"expected_version": 1, "activities": []}),
        ("POST", f"/assessments/{ours['id']}/run", {"expected_version": 1}),
        ("POST", f"/assessments/{ours['id']}/submit", {"expected_version": 1}),
        (
            "PATCH",
            f"/assessments/{ours['id']}/findings/{finding}",
            {"expected_version": 1, "decision": "accept"},
        ),
        ("POST", f"/assessments/{ours['id']}/sign-off", {"expected_version": 1}),
    ]
    for method, path, body in attempts:
        assert (await other.call(method, path, body)).status_code == 404, path


async def test_nothing_without_a_login(client: AsyncClient) -> None:
    assert (await client.get("/assessments")).status_code == 401
    assert (await client.post("/assessments", json={"title": "x"})).status_code == 401


async def test_the_server_sets_the_author_status_and_scores(
    client: AsyncClient, queue: FakeQueue
) -> None:
    engineer = await _as(client, ENGINEER)
    sneaky = await engineer.call(
        "POST", "/assessments", {"title": "x", "status": "reviewed", "org_id": str(uuid.uuid4())}
    )
    assert sneaky.status_code == 422
    submitted = await _submitted(engineer, queue)
    reviewer = await _as(client, REVIEWER)
    scored = await reviewer.call(
        "PATCH",
        f"/assessments/{submitted['id']}/findings/{submitted['findings'][0]['id']}",
        {"expected_version": submitted["version"], "decision": "edit", "inherent_score": 1},
    )
    assert scored.status_code == 422


# ------------------------------------------------------------------ state and versions


async def test_a_stale_view_is_refused(client: AsyncClient) -> None:
    engineer = await _as(client, ENGINEER)
    draft = await _draft(engineer)
    first = await engineer.call(
        "PATCH", f"/assessments/{draft['id']}", {"expected_version": 1, "title": "First"}
    )
    assert _ok(first)["version"] == 2
    second = await engineer.call(
        "PATCH", f"/assessments/{draft['id']}", {"expected_version": 1, "title": "Second"}
    )
    assert second.status_code == 409


async def test_an_unchanged_save_makes_no_new_version(
    client: AsyncClient, session: AsyncSession
) -> None:
    engineer = await _as(client, ENGINEER)
    draft = await _draft(engineer)
    same = _ok(
        await engineer.call(
            "PATCH", f"/assessments/{draft['id']}", {"expected_version": 1, "title": draft["title"]}
        )
    )
    assert same["version"] == 1 and await _audits(session, "assessment.updated") == []


async def test_no_changes_while_a_run_is_queued_and_no_second_run(
    client: AsyncClient, queue: FakeQueue
) -> None:
    engineer = await _as(client, ENGINEER)
    draft = await _mapped(engineer)
    queued = _ok(
        await engineer.call(
            "POST", f"/assessments/{draft['id']}/run", {"expected_version": draft["version"]}
        ),
        202,
    )
    again = await engineer.call(
        "POST", f"/assessments/{draft['id']}/run", {"expected_version": queued["version"]}
    )
    assert again.status_code == 409 and len(queue.analysis_jobs) == 1
    edit = await engineer.call(
        "PATCH",
        f"/assessments/{draft['id']}",
        {"expected_version": queued["version"], "title": "x"},
    )
    assert edit.status_code == 409


async def test_a_submitted_assessment_cannot_change(client: AsyncClient, queue: FakeQueue) -> None:
    engineer = await _as(client, ENGINEER)
    submitted = await _submitted(engineer, queue)
    edit = await engineer.call(
        "PATCH",
        f"/assessments/{submitted['id']}",
        {"expected_version": submitted["version"], "title": "x"},
    )
    assert edit.status_code == 409


async def test_a_run_needs_every_mapping_confirmed(client: AsyncClient) -> None:
    engineer = await _as(client, ENGINEER)
    draft = await _draft(engineer)
    mapped = _ok(
        await engineer.call(
            "PUT",
            f"/assessments/{draft['id']}/activities",
            {"expected_version": 1, "activities": LINES},
        )
    )
    assert not mapped["permissions"]["can_run"]
    run = await engineer.call(
        "POST", f"/assessments/{draft['id']}/run", {"expected_version": mapped["version"]}
    )
    assert run.status_code == 422 and "2 activities" in run.json()["detail"]


async def test_submitting_needs_a_finished_run(client: AsyncClient) -> None:
    engineer = await _as(client, ENGINEER)
    draft = await _mapped(engineer)
    submit = await engineer.call(
        "POST", f"/assessments/{draft['id']}/submit", {"expected_version": draft["version"]}
    )
    assert submit.status_code == 422


async def test_sign_off_needs_every_finding_decided(client: AsyncClient, queue: FakeQueue) -> None:
    engineer = await _as(client, ENGINEER)
    submitted = await _submitted(engineer, queue)
    reviewer = await _as(client, REVIEWER)
    early = await reviewer.call(
        "POST",
        f"/assessments/{submitted['id']}/sign-off",
        {"expected_version": submitted["version"]},
    )
    assert early.status_code == 422 and "still need a decision" in early.json()["detail"]


async def test_a_queue_outage_fails_the_run_visibly(client: AsyncClient, queue: FakeQueue) -> None:
    engineer = await _as(client, ENGINEER)
    draft = await _mapped(engineer)
    queue.broken = True
    run = await engineer.call(
        "POST", f"/assessments/{draft['id']}/run", {"expected_version": draft["version"]}
    )
    assert run.status_code == 503
    after = _ok(await engineer.call("GET", f"/assessments/{draft['id']}"))
    assert after["run_status"] == "failed" and "couldn't be queued" in after["run_error"]
    assert after["permissions"]["can_run"]  # the user can simply try again


# ------------------------------------------------------------------ residual risk


async def test_residual_risk_only_lower_with_a_reason_and_only_when_scored(
    client: AsyncClient, queue: FakeQueue
) -> None:
    engineer = await _as(client, ENGINEER)
    submitted = await _submitted(engineer, queue)
    scored = submitted["findings"][0]
    unscored = next(f for f in submitted["findings"] if f["inherent"] is None)
    reviewer = await _as(client, REVIEWER)

    async def edit(finding: dict[str, Any], **values: Any) -> Response:
        return await reviewer.call(
            "PATCH",
            f"/assessments/{submitted['id']}/findings/{finding['id']}",
            {"expected_version": submitted["version"], "decision": "edit", **values},
        )

    higher = await edit(scored, residual_severity=5, residual_likelihood=4, residual_reason="x")
    assert higher.status_code == 422 and "higher" in higher.json()["detail"]
    no_reason = await edit(scored, residual_severity=2, residual_likelihood=2)
    assert no_reason.status_code == 422 and "reason" in no_reason.json()["detail"]
    one_value = await edit(scored, residual_severity=2, residual_reason="x")
    assert one_value.status_code == 422
    on_unscored = await edit(
        unscored, residual_severity=1, residual_likelihood=1, residual_reason="x"
    )
    assert on_unscored.status_code == 422 and "scored" in on_unscored.json()["detail"]
    reject = await reviewer.call(
        "PATCH",
        f"/assessments/{submitted['id']}/findings/{scored['id']}",
        {"expected_version": submitted["version"], "decision": "reject"},
    )
    assert reject.status_code == 422  # a rejection says why


# ------------------------------------------------------------------ activities


async def test_mapping_runs_once_per_line_text(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    reply = json.dumps({"mappings": [{"line": 1, "code": "lifting"}]})
    provider = Scripted(reply)
    monkeypatch.setattr("app.api.assessments.get_llm_provider", lambda: provider)
    engineer = await _as(client, ENGINEER)
    await set_technical_details(client, engineer.csrf, False)
    draft = await _draft(engineer)
    lines = [{"raw_text": "Hot work"}, {"raw_text": "Swing the new valve into place"}]

    first = _ok(
        await engineer.call(
            "PUT",
            f"/assessments/{draft['id']}/activities",
            {"expected_version": 1, "activities": lines},
        )
    )
    assert [a["mapping_method"] for a in first["activities"]] == ["exact", "llm"]
    assert first["activities"][1]["activity"]["code"] == "lifting"
    assert len(provider.requests) == 1
    assert first["usage"] is None  # tokens and cost need technical details (ADR-075, ADR-090)

    # Saving the same lines again, as the page echoes them back, calls no model.
    echoed = [
        {**line, "activity_code": a["activity"]["code"]}
        for line, a in zip(lines, first["activities"], strict=True)
    ]
    again = _ok(
        await engineer.call(
            "PUT",
            f"/assessments/{draft['id']}/activities",
            {"expected_version": first["version"], "activities": echoed},
        )
    )
    assert again["version"] == first["version"] and len(provider.requests) == 1
    assert [a["mapping_method"] for a in again["activities"]] == ["exact", "llm"]

    # The user clears the LLM's mapping: the line stays unmapped, no model call.
    cleared = _ok(
        await engineer.call(
            "PUT",
            f"/assessments/{draft['id']}/activities",
            {"expected_version": again["version"], "activities": [echoed[0], lines[1]]},
        )
    )
    assert cleared["activities"][1]["activity"] is None and len(provider.requests) == 1

    # The admin sees what the one model call used.
    admin = await _as(client, ADMIN)
    assert (
        _ok(await admin.call("GET", f"/assessments/{draft['id']}"))["usage"]["input_tokens"] == 1000
    )


async def test_a_mapping_call_is_paid_for_even_when_the_save_is_refused(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another tab saves while the LLM maps a line: the save gets 409, but the model was
    called, so its tokens and cost still count towards the assessment."""
    engineer = await _as(client, ENGINEER)
    await set_technical_details(client, engineer.csrf, False)
    draft = await _draft(engineer)

    class EditedMeanwhile(Scripted):
        async def stream(self, request: LLMRequest) -> AsyncIterator[StreamEvent]:
            _ok(
                await engineer.call(
                    "PATCH",
                    f"/assessments/{draft['id']}",
                    {"expected_version": 1, "title": "Renamed in another tab"},
                )
            )
            async for event in super().stream(request):
                yield event

    provider = EditedMeanwhile(json.dumps({"mappings": [{"line": 1, "code": "lifting"}]}))
    monkeypatch.setattr("app.api.assessments.get_llm_provider", lambda: provider)

    refused = await engineer.call(
        "PUT",
        f"/assessments/{draft['id']}/activities",
        {"expected_version": 1, "activities": [{"raw_text": "Swing the new valve into place"}]},
    )
    assert refused.status_code == 409, refused.text
    after = _ok(await engineer.call("GET", f"/assessments/{draft['id']}"))
    assert after["activities"] == [] and after["version"] == 2
    assert after["usage"] is None  # the engineer doesn't see cost (ADR-075, ADR-090)
    admin = await _as(client, ADMIN)
    usage = _ok(await admin.call("GET", f"/assessments/{draft['id']}"))["usage"]
    assert usage["input_tokens"] == 1000
    assert usage["output_tokens"] == 200


async def test_the_model_and_prompt_of_a_run_need_technical_details(
    client: AsyncClient, session: AsyncSession
) -> None:
    """Model names are technical details (ADR-090): an engineer sees them only with the
    preference on; an admin always does."""
    engineer = await _as(client, ENGINEER)
    await set_technical_details(client, engineer.csrf, False)
    draft = await _draft(engineer)
    await session.execute(
        update(JobAssessment)
        .where(JobAssessment.id == uuid.UUID(draft["id"]))
        .values(llm_model="claude-sonnet-5-5", prompt_version="explain-findings-v1")
    )
    await session.commit()
    hidden = _ok(await engineer.call("GET", f"/assessments/{draft['id']}"))
    assert hidden["llm_model"] is None and hidden["prompt_version"] is None

    await set_technical_details(client, engineer.csrf, True)
    shown = _ok(await engineer.call("GET", f"/assessments/{draft['id']}"))
    assert shown["llm_model"] == "claude-sonnet-5-5" and shown["usage"] is not None

    admin = await _as(client, ADMIN)
    await set_technical_details(client, admin.csrf, False)
    assert _ok(await admin.call("GET", f"/assessments/{draft['id']}"))["llm_model"]


async def test_a_line_naming_two_activities_shows_its_candidates(client: AsyncClient) -> None:
    engineer = await _as(client, ENGINEER)
    draft = await _draft(engineer)
    mapped = _ok(
        await engineer.call(
            "PUT",
            f"/assessments/{draft['id']}/activities",
            {"expected_version": 1, "activities": [{"raw_text": "Welding during the refuelling"}]},
        )
    )
    [line] = mapped["activities"]
    assert line["activity"] is None
    assert {c["code"] for c in line["candidates"]} >= {"hot_work", "fuel_transfer"}


async def test_unknown_codes_are_refused(client: AsyncClient) -> None:
    engineer = await _as(client, ENGINEER)
    draft = await _draft(engineer)
    line = {"raw_text": "x", "activity_code": "teleporting", "confirmed": True}
    bad_line = await engineer.call(
        "PUT",
        f"/assessments/{draft['id']}/activities",
        {"expected_version": 1, "activities": [line]},
    )
    assert bad_line.status_code == 422 and "teleporting" in bad_line.json()["detail"]
    bad_control = await engineer.call(
        "POST", "/assessments", {"title": "x", "controls_in_place": ["magic"]}
    )
    assert bad_control.status_code == 422


async def test_changing_the_lines_clears_old_findings(
    client: AsyncClient, queue: FakeQueue
) -> None:
    engineer = await _as(client, ENGINEER)
    done = await _analysed(engineer, queue)
    assert done["findings"]
    fewer = [
        {**LINES[0], "activity_code": "hot_work", "confirmed": True},
    ]
    changed = _ok(
        await engineer.call(
            "PUT",
            f"/assessments/{done['id']}/activities",
            {"expected_version": done["version"], "activities": fewer},
        )
    )
    assert changed["findings"] == [] and changed["run_status"] == "idle"


# ------------------------------------------------------------------ history


async def test_history_lists_newest_first_with_counts_and_filters(
    client: AsyncClient, queue: FakeQueue
) -> None:
    engineer = await _as(client, ENGINEER)
    analysed = await _analysed(engineer, queue)
    await _draft(engineer, title="Scaffold inspection")
    admin = await _as(client, ADMIN)
    await _draft(admin, title="Admin's own job")

    everything = _ok(await admin.call("GET", "/assessments"))
    assert everything["total"] == 3
    assert everything["items"][0]["title"] == "Admin's own job"
    item = next(i for i in everything["items"] if i["id"] == analysed["id"])
    assert item["finding_count"] == len(analysed["findings"]) == item["pending_count"]
    assert item["highest_level"] == "High" and item["created_by"]["full_name"]

    mine = _ok(await admin.call("GET", "/assessments?mine=true"))
    assert [i["title"] for i in mine["items"]] == ["Admin's own job"]
    drafts = _ok(await admin.call("GET", "/assessments?status=draft&limit=1"))
    assert drafts["total"] == 3 and len(drafts["items"]) == 1


def _overlap_text(finding: dict[str, Any]) -> str:
    (pair,) = finding["why_flagged"]["pairs"]
    detail: str = next(c["detail"] for c in pair["checks"] if c["condition"] == "time_overlap")
    return detail


async def test_times_are_explained_in_the_authors_timezone(
    client: AsyncClient, queue: FakeQueue
) -> None:
    """The lines run 08:00-12:00 UTC; the author planned them in Lagos (UTC+1), ADR-070."""
    api = await _as(client, ENGINEER)
    done = await _analysed(api, queue, timezone="Africa/Lagos")
    assert done["timezone"] == "Africa/Lagos"
    rule = next(f for f in done["findings"] if f["why_flagged"].get("rule") == "R-HW-FUEL-01")
    assert _overlap_text(rule) == "overlap 09:00-13:00 WAT"


async def test_the_timezone_defaults_to_utc_and_must_be_a_real_zone(
    client: AsyncClient, queue: FakeQueue
) -> None:
    api = await _as(client, ENGINEER)
    assert (await _draft(api))["timezone"] == "UTC"
    for name in ("Mars/Olympus", "Africa"):  # "Africa" is a folder of zones, not a zone
        refused = await api.call("POST", "/assessments", {"title": "x", "timezone": name})
        assert refused.status_code == 422, name
