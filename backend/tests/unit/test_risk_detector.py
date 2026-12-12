"""The deterministic detector (spec §7.4 steps 2-3, ADR-048, ADR-049).

Hand-written scenarios pin down each piece of the semantics; a generated test then
checks every seeded rule fires when its conditions hold, and stays quiet when any
one of them is broken (the false-positive traps)."""

from datetime import UTC, datetime

import pytest

from app.risk.detector import JobActivity, JobInput, RiskKnowledge, detect
from app.risk.seeds import Rule, get_seeds

KNOWLEDGE = RiskKnowledge.from_seeds(get_seeds())
ALL_CONTROLS = frozenset(c.code for c in get_seeds().controls)


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 7, hour, minute, tzinfo=UTC)


def act(
    key: str,
    activity: str,
    zone: str | None = "Unit 3",
    start: datetime | None = None,
    end: datetime | None = None,
) -> JobActivity:
    return JobActivity(
        key=key,
        activity=activity,
        zone=zone,
        start=start if start is not None else at(8),
        end=end if end is not None else at(12),
    )


def job(*activities: JobActivity, controls: frozenset[str] = ALL_CONTROLS) -> JobInput:
    return JobInput(activities=list(activities), controls_in_place=controls)


def fired(detection: object, rule_id: str) -> bool:
    return any(f.rule_id == rule_id for f in detection.findings)  # type: ignore[attr-defined]


def finding(detection: object, rule_id: str):  # type: ignore[no-untyped-def]
    return next(f for f in detection.findings if f.rule_id == rule_id)  # type: ignore[attr-defined]


# ---------------------------------------------------------------- scenarios


def test_hot_work_beside_fuel_transfer_fires_with_its_reasons() -> None:
    result = detect(job(act("a", "hot_work"), act("b", "fuel_transfer")), KNOWLEDGE)
    hit = finding(result, "R-HW-FUEL-01")
    assert hit.hazard == "flammable_atmosphere"
    assert (hit.score.score, hit.score.level) == (15, "High")
    assert hit.activity_keys == ("a", "b")
    (pair,) = hit.pairs
    assert [(c.condition, c.status) for c in pair.checks] == [
        ("same_zone", "met"),
        ("time_overlap", "met"),
    ]
    assert hit.why_flagged()["rule"] == "R-HW-FUEL-01"


@pytest.mark.parametrize(
    ("fuel", "why"),
    [
        (act("b", "fuel_transfer", zone="Tank farm"), "another zone"),
        (act("b", "fuel_transfer", start=at(13), end=at(15)), "a later window"),
        (act("b", "fuel_transfer", start=at(12), end=at(14)), "back to back: 12:00 is free"),
    ],
)
def test_traps_other_zone_or_time_do_not_fire(fuel: JobActivity, why: str) -> None:
    assert not fired(detect(job(act("a", "hot_work"), fuel), KNOWLEDGE), "R-HW-FUEL-01"), why


def test_zones_match_ignoring_case_and_spacing() -> None:
    result = detect(
        job(act("a", "hot_work", zone="Unit  3 "), act("b", "fuel_transfer", zone="unit 3")),
        KNOWLEDGE,
    )
    assert fired(result, "R-HW-FUEL-01")


def test_a_blank_zone_is_assumed_to_match_and_says_so() -> None:
    result = detect(job(act("a", "hot_work"), act("b", "fuel_transfer", zone=None)), KNOWLEDGE)
    hit = finding(result, "R-HW-FUEL-01")
    zone = next(c for c in hit.pairs[0].checks if c.condition == "same_zone")
    assert zone.status == "assumed" and "b" in zone.detail
    assert hit.assumed


def test_a_missing_time_window_is_assumed_to_overlap() -> None:
    fuel = JobActivity(key="b", activity="fuel_transfer", zone="Unit 3", start=at(9), end=None)
    hit = finding(detect(job(act("a", "hot_work"), fuel), KNOWLEDGE), "R-HW-FUEL-01")
    overlap = next(c for c in hit.pairs[0].checks if c.condition == "time_overlap")
    assert overlap.status == "assumed"


def test_one_activity_cannot_be_both_sides_of_a_rule() -> None:
    # "Lifting with other work nearby" needs *another* activity; a lone lift is not one.
    assert not fired(detect(job(act("a", "lifting")), KNOWLEDGE), "R-LIFT-PERS-01")
    two_lifts = job(act("a", "lifting"), act("b", "lifting"))
    assert fired(detect(two_lifts, KNOWLEDGE), "R-LIFT-PERS-01")


def test_a_rule_fires_once_listing_every_pair() -> None:
    result = detect(
        job(act("a", "hot_work"), act("b", "fuel_transfer"), act("c", "chemical_transfer")),
        KNOWLEDGE,
    )
    hits = [f for f in result.findings if f.rule_id == "R-HW-FUEL-01"]
    assert len(hits) == 1
    assert [(p.anchor, p.partner) for p in hits[0].pairs] == [("a", "b"), ("a", "c")]
    assert hits[0].activity_keys == ("a", "b", "c")


def test_a_missing_safeguard_fires_and_a_confirmed_one_does_not() -> None:
    missing = job(act("a", "electrical_work"), controls=ALL_CONTROLS - {"isolation_verified"})
    hit = finding(detect(missing, KNOWLEDGE), "R-ELEC-ISO-01")
    assert hit.missing_controls == ("isolation_verified",)
    assert not fired(detect(job(act("a", "electrical_work")), KNOWLEDGE), "R-ELEC-ISO-01")


def test_an_unticked_checklist_counts_as_missing() -> None:
    result = detect(job(act("a", "excavation"), controls=frozenset()), KNOWLEDGE)
    assert fired(result, "R-EXC-UTIL-01")


def test_a_switched_off_rule_never_fires() -> None:
    rules = [
        r.model_copy(update={"is_active": False}) if r.id == "R-HW-FUEL-01" else r
        for r in KNOWLEDGE.rules
    ]
    knowledge = RiskKnowledge(activities=KNOWLEDGE.activities, rules=rules, matrix=KNOWLEDGE.matrix)
    result = detect(job(act("a", "hot_work"), act("b", "fuel_transfer")), knowledge)
    assert not fired(result, "R-HW-FUEL-01")


def test_findings_are_sorted_by_score_then_rule() -> None:
    # No checklist ticked, so safeguard rules fire too and some scores tie.
    result = detect(
        job(
            act("a", "hot_work"),
            act("b", "fuel_transfer"),
            act("c", "lifting"),
            controls=frozenset(),
        ),
        KNOWLEDGE,
    )
    keys = [(-f.score.score, f.rule_id) for f in result.findings]
    assert keys == sorted(keys)
    assert len({k[0] for k in keys}) < len(keys)  # at least one tie, broken by rule id


def test_inherent_hazards_are_unscored_and_marked_when_a_rule_covers_them() -> None:
    alone = detect(job(act("a", "hot_work")), KNOWLEDGE)
    hazards = {h.hazard: h for h in alone.inherent}
    assert set(hazards) == {"fire", "flammable_atmosphere", "burns", "hazardous_fumes"}
    assert all(h.covered_by is None and h.rationale for h in alone.inherent)

    clash = detect(job(act("a", "hot_work"), act("b", "fuel_transfer")), KNOWLEDGE)
    covered = {(h.activity, h.hazard): h.covered_by for h in clash.inherent}
    assert covered[("hot_work", "flammable_atmosphere")] == "R-HW-FUEL-01"
    assert covered[("hot_work", "burns")] is None


def test_an_activity_outside_the_taxonomy_is_reported_not_fatal() -> None:
    result = detect(job(act("a", "underwater_welding"), act("b", "hot_work")), KNOWLEDGE)
    assert result.unmapped == ("a",)


def test_a_window_ending_before_it_starts_is_refused() -> None:
    with pytest.raises(ValueError, match="ends before it starts"):
        act("a", "hot_work", start=at(12), end=at(9))


# ---------------------------------------------------------------- every rule


def _partner(rule: Rule) -> str:
    if rule.when.activities_any:
        return rule.when.activities_any[0]
    # any_other_activity: pick an activity no rule anchors on with this one
    return "scaffolding" if rule.when.activities_all[0] != "scaffolding" else "radiography"


def _firing_job(rule: Rule, *, zone: str = "Unit 3", start: int = 8) -> JobInput:
    activities = [act("anchor", code) for code in rule.when.activities_all]
    if rule.when.has_partner:
        partner = act("partner", _partner(rule), zone=zone, start=at(start), end=at(start + 2))
        activities.append(partner)
    return job(*activities, controls=ALL_CONTROLS - set(rule.when.controls_missing_any))


RULES = get_seeds().rules


@pytest.mark.parametrize("rule", RULES, ids=[r.id for r in RULES])
def test_every_rule_fires_when_its_conditions_hold(rule: Rule) -> None:
    assert fired(detect(_firing_job(rule), KNOWLEDGE), rule.id)


@pytest.mark.parametrize("rule", RULES, ids=[r.id for r in RULES])
def test_every_rule_stays_quiet_when_a_condition_is_broken(rule: Rule) -> None:
    conditions = rule.when.conditions
    if conditions.same_zone:
        assert not fired(detect(_firing_job(rule, zone="Elsewhere"), KNOWLEDGE), rule.id)
    if conditions.time_overlap:
        assert not fired(detect(_firing_job(rule, start=14), KNOWLEDGE), rule.id)
    if rule.when.controls_missing_any:
        safe = _firing_job(rule)
        safe = JobInput(activities=safe.activities, controls_in_place=ALL_CONTROLS)
        assert not fired(detect(safe, KNOWLEDGE), rule.id)
    if rule.when.has_partner:  # the anchor on its own isn't an interaction
        alone = job(*(act("anchor", c) for c in rule.when.activities_all))
        assert not fired(detect(alone, KNOWLEDGE), rule.id)


# ---------------------------------------------------------------- times shown to people
# The browser sends UTC; people plan in local time. The overlap a reviewer (and the LLM)
# reads must be in the assessment's timezone and say which zone it is (ADR-070).


def overlap_detail(timezone: str, *activities: JobActivity) -> str:
    result = detect(JobInput(activities=list(activities), timezone=timezone), KNOWLEDGE)
    (pair,) = finding(result, "R-HW-FUEL-01").pairs
    detail: str = next(c.detail for c in pair.checks if c.condition == "time_overlap")
    return detail


def test_overlap_is_shown_in_the_assessments_timezone() -> None:
    # Entered in Lagos (UTC+1) as 09:00-13:00 and 10:00-12:00; stored as UTC.
    detail = overlap_detail(
        "Africa/Lagos",
        act("a", "hot_work", start=at(8), end=at(12)),
        act("b", "fuel_transfer", start=at(9), end=at(11)),
    )
    assert detail == "overlap 10:00-12:00 WAT"


def test_overlap_crossing_midnight_shows_the_dates() -> None:
    late, next_day = at(21), datetime(2026, 12, 8, 2, 0, tzinfo=UTC)
    detail = overlap_detail(
        "UTC",
        act("a", "hot_work", start=late, end=next_day),
        act("b", "fuel_transfer", start=late, end=next_day),
    )
    assert detail == "overlap 7 Dec 21:00 - 8 Dec 02:00 UTC"


def test_overlap_without_a_timezone_is_labelled_utc() -> None:
    detail = overlap_detail("UTC", act("a", "hot_work"), act("b", "fuel_transfer"))
    assert detail == "overlap 08:00-12:00 UTC"


def test_an_unknown_timezone_is_refused() -> None:
    with pytest.raises(ValueError, match="Unknown timezone"):
        JobInput(activities=[], timezone="Mars/Olympus")


# zoneinfo finds a zone by opening a file, so names that are folders or extra files on
# disk, or that the OS path rules bend, aren't zones. They must be refused, the same way
# on every platform, and never as an OSError (that would be a 500 from the API).
@pytest.mark.parametrize("name", ["Africa", "America", "posixrules", "localtime", "UTC "])
def test_only_named_iana_zones_are_accepted(name: str) -> None:
    with pytest.raises(ValueError, match="Unknown timezone"):
        JobInput(activities=[], timezone=name)
