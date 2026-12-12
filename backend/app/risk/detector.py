"""The deterministic risk detector (spec §7.4 steps 2-3).

A pure function of a job (activities with zones and time windows, the safeguard checks
confirmed) and an org's knowledge (taxonomy, rules, matrix). No database, no model:
the same input always gives the same findings, so every rule has exact unit tests and
the risk eval runs in CI for free. The LLM (Phase 7) only explains what this decided.

Semantics (ADR-048, ADR-049):
- `activities_all`: each code must be in the job. Zone and time conditions are checked
  between the activities of its first code (the anchor) and the partner.
- `activities_any` / `any_other_activity`: the partner, always a *different* job
  activity, so one line can't satisfy both sides of a rule.
- `same_zone`: zones equal after normalising case and spacing. `time_overlap`:
  half-open windows, so 08:00-12:00 and 12:00-14:00 don't overlap.
- A blank zone or incomplete window is *assumed* to match, and the check says so.
- `controls_missing_any`: fires when a listed safeguard check isn't confirmed; an
  unticked check counts as missing.
- One finding per rule, listing every pair that met the conditions.
- Inherent hazards (the taxonomy's activity -> hazard links) carry no score; one a
  fired rule already covers for that activity is marked `covered_by` that rule.
"""

import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from functools import cache
from importlib import resources
from typing import Any, Literal
from zoneinfo import ZoneInfo

from app.risk.matrix import RiskScore, score
from app.risk.seeds import Activity, Matrix, RiskSeeds, Rule

ConditionName = Literal["same_zone", "time_overlap"]
CheckStatus = Literal["met", "assumed"]


@dataclass(frozen=True)
class JobActivity:
    key: str  # the caller's id for this line (a job_activities row in Phase 7)
    activity: str  # taxonomy code
    zone: str | None = None
    start: datetime | None = None
    end: datetime | None = None

    def __post_init__(self) -> None:
        if self.start and self.end and self.end <= self.start:
            raise ValueError(f"Activity '{self.key}' ends before it starts.")


@dataclass(frozen=True)
class JobInput:
    activities: list[JobActivity]
    controls_in_place: frozenset[str] = frozenset()
    # IANA name. Times arrive in UTC; the explanation people read uses this zone (ADR-070).
    timezone: str = "UTC"

    def __post_init__(self) -> None:
        zone_of(self.timezone)  # fail early on a name that isn't an IANA zone


@cache
def _iana_zones() -> frozenset[str]:
    """Every zone name in the pinned tzdata package: the same list on every platform.

    Asking ZoneInfo() alone isn't enough: it opens a file by that name, so a folder
    ("Africa") raises OSError, and the OS's own zone files and path rules let through
    names such as "localtime" (Linux) or "UTC " (Windows).
    """
    zones = resources.files("tzdata").joinpath("zones").read_text(encoding="utf-8")
    return frozenset(zones.split())


def zone_of(name: str) -> ZoneInfo:
    if name not in _iana_zones():
        raise ValueError(f"Unknown timezone {name!r}.")
    return ZoneInfo(name)


def _clock(start: datetime, end: datetime, zone: ZoneInfo) -> str:
    """A window as people planned it: local times, dates only when it crosses midnight."""
    a, b = start.astimezone(zone), end.astimezone(zone)
    if a.date() == b.date():
        return f"{a:%H:%M}-{b:%H:%M} {b.tzname()}"
    return f"{a.day} {a:%b %H:%M} - {b.day} {b:%b %H:%M} {b.tzname()}"


@dataclass(frozen=True)
class RiskKnowledge:
    """An org's knowledge as the detector needs it (from the YAML or the database)."""

    activities: list[Activity]
    rules: list[Rule]
    matrix: Matrix

    @classmethod
    def from_seeds(cls, seeds: RiskSeeds) -> "RiskKnowledge":
        return cls(activities=list(seeds.activities), rules=list(seeds.rules), matrix=seeds.matrix)


@dataclass(frozen=True)
class ConditionCheck:
    condition: ConditionName
    status: CheckStatus
    detail: str


@dataclass(frozen=True)
class Pair:
    anchor: str
    partner: str
    checks: tuple[ConditionCheck, ...]


@dataclass(frozen=True)
class RuleFinding:
    rule_id: str
    rule_name: str
    hazard: str
    activity_keys: tuple[str, ...]
    pairs: tuple[Pair, ...]
    missing_controls: tuple[str, ...]
    score: RiskScore
    rationale: str
    suggested_controls: tuple[str, ...]

    @property
    def assumed(self) -> bool:
        return any(c.status == "assumed" for p in self.pairs for c in p.checks)

    def why_flagged(self) -> dict[str, Any]:
        """Which rule fired and which conditions were met or assumed (JSON-ready)."""
        return {
            "rule": self.rule_id,
            "activities": list(self.activity_keys),
            "pairs": [asdict(p) for p in self.pairs],
            "missing_controls": list(self.missing_controls),
        }


@dataclass(frozen=True)
class InherentHazard:
    activity: str  # taxonomy code
    activity_keys: tuple[str, ...]
    hazard: str
    rationale: str
    covered_by: str | None = None  # a fired rule about the same hazard and activity


@dataclass(frozen=True)
class Detection:
    findings: tuple[RuleFinding, ...]  # highest score first
    inherent: tuple[InherentHazard, ...]  # not scored
    unmapped: tuple[str, ...] = field(default=())  # job lines outside the taxonomy


# ------------------------------------------------------------------ conditions


def _zone_key(zone: str | None) -> str | None:
    if zone is None or not zone.strip():
        return None
    return re.sub(r"\s+", " ", zone).strip().casefold()


def _same_zone(a: JobActivity, b: JobActivity) -> ConditionCheck | None:
    za, zb = _zone_key(a.zone), _zone_key(b.zone)
    if za is None or zb is None:
        blank = ", ".join(x.key for x, z in ((a, za), (b, zb)) if z is None)
        return ConditionCheck("same_zone", "assumed", f"zone not given for {blank}")
    if za != zb:
        return None
    return ConditionCheck("same_zone", "met", f"both in '{(a.zone or '').strip()}'")


def _time_overlap(a: JobActivity, b: JobActivity, zone: ZoneInfo) -> ConditionCheck | None:
    if a.start is None or a.end is None or b.start is None or b.end is None:
        incomplete = [x.key for x in (a, b) if x.start is None or x.end is None]
        detail = f"time window not complete for {', '.join(incomplete)}"
        return ConditionCheck("time_overlap", "assumed", detail)
    if not (a.start < b.end and b.start < a.end):
        return None
    start, end = max(a.start, b.start), min(a.end, b.end)
    return ConditionCheck("time_overlap", "met", f"overlap {_clock(start, end, zone)}")


def _pair(rule: Rule, anchor: JobActivity, partner: JobActivity, zone: ZoneInfo) -> Pair | None:
    checks: list[ConditionCheck] = []
    tests = (
        (rule.when.conditions.same_zone, _same_zone),
        (rule.when.conditions.time_overlap, lambda a, b: _time_overlap(a, b, zone)),
    )
    for wanted, test in tests:
        if wanted:
            check = test(anchor, partner)
            if check is None:
                return None
            checks.append(check)
    return Pair(anchor.key, partner.key, tuple(checks))


# ------------------------------------------------------------------ rules


def _evaluate(rule: Rule, job: JobInput, matrix: Matrix) -> RuleFinding | None:
    when = rule.when
    by_code: dict[str, list[JobActivity]] = {}
    for activity in job.activities:
        by_code.setdefault(activity.activity, []).append(activity)
    if not all(code in by_code for code in when.activities_all):
        return None

    missing = tuple(c for c in when.controls_missing_any if c not in job.controls_in_place)
    if when.controls_missing_any and not missing:
        return None

    anchors = by_code[when.activities_all[0]]
    pairs: list[Pair] = []
    if when.has_partner:
        for anchor in anchors:
            for partner in job.activities:
                if partner.key == anchor.key:
                    continue
                if when.activities_any and partner.activity not in when.activities_any:
                    continue
                pair = _pair(rule, anchor, partner, zone_of(job.timezone))
                if pair is not None:
                    pairs.append(pair)
        if not pairs:
            return None
        involved = {k for p in pairs for k in (p.anchor, p.partner)}
    else:
        involved = {a.key for code in when.activities_all for a in by_code[code]}

    order = [a.key for a in job.activities]
    return RuleFinding(
        rule_id=rule.id,
        rule_name=rule.name,
        hazard=rule.hazard,
        activity_keys=tuple(k for k in order if k in involved),
        pairs=tuple(pairs),
        missing_controls=missing,
        score=score(matrix, rule.base_severity, rule.base_likelihood),
        rationale=rule.rationale,
        suggested_controls=tuple(rule.suggested_controls),
    )


def _inherent(
    job: JobInput, knowledge: RiskKnowledge, findings: list[RuleFinding]
) -> list[InherentHazard]:
    taxonomy = {a.code: a for a in knowledge.activities}
    covered: dict[tuple[str, str], str] = {}
    code_of = {a.key: a.activity for a in job.activities}
    for f in findings:  # highest score first, so the strongest rule is named
        for key in f.activity_keys:
            covered.setdefault((code_of[key], f.hazard), f.rule_id)

    hazards: list[InherentHazard] = []
    seen: list[str] = []
    for activity in job.activities:
        if activity.activity in taxonomy and activity.activity not in seen:
            seen.append(activity.activity)
    for code in seen:
        keys = tuple(a.key for a in job.activities if a.activity == code)
        for link in taxonomy[code].hazards:
            hazards.append(
                InherentHazard(
                    activity=code,
                    activity_keys=keys,
                    hazard=link.hazard,
                    rationale=link.rationale,
                    covered_by=covered.get((code, link.hazard)),
                )
            )
    return hazards


def detect(job: JobInput, knowledge: RiskKnowledge) -> Detection:
    known = {a.code for a in knowledge.activities}
    findings = [
        finding
        for rule in knowledge.rules
        if rule.is_active and (finding := _evaluate(rule, job, knowledge.matrix)) is not None
    ]
    findings.sort(key=lambda f: (-f.score.score, f.rule_id))
    return Detection(
        findings=tuple(findings),
        inherent=tuple(_inherent(job, knowledge, findings)),
        unmapped=tuple(a.key for a in job.activities if a.activity not in known),
    )
