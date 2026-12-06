"""Risk detection eval (spec §9): the shipped rules against hand-written job scenarios.

`eval/risk_cases.jsonl` holds 20 jobs. Each lists the rules that should fire and, for
false-positive traps, the rules that must not (e.g. hot work and refuelling in
different zones). The expectations were written from the job descriptions, not
copied from the detector's output; a disagreement is investigated, never "fixed" by
editing the expectation to match.

Scoring: per rule and overall, precision = right firings / all firings and recall =
right firings / expected firings. A trap false positive is a must-not-fire rule that
fired. A rule never expected and never fired has no score (None), not a perfect one.

No database and no model: the knowledge comes from the YAML seeds, and the detector is
deterministic, so this runs in CI (spec targets: recall >= 0.90, zero trap false
positives). One case is a known limitation, kept on purpose and reported as a miss.
"""

import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.evaluation.dataset import REPO_ROOT
from app.evaluation.retrieval import write_report
from app.risk.detector import JobActivity, JobInput, RiskKnowledge, detect
from app.risk.seeds import RiskSeeds, get_seeds

CASES_FILE = REPO_ROOT / "eval" / "risk_cases.jsonl"
CASE_DAY = datetime(2026, 1, 5, tzinfo=UTC)  # case times are HH:MM on one day
CI_MIN_RECALL = 0.9

HourMinute = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class CaseActivity(_Strict):
    key: str
    activity: str
    zone: str | None
    start: HourMinute | None
    end: HourMinute | None


class RiskCase(_Strict):
    id: str
    title: str
    description: str
    activities: list[CaseActivity] = Field(min_length=1)
    controls_missing: list[str]
    expected_rules: list[str]
    must_not_fire: list[str]
    limitation: str | None = None


@dataclass(frozen=True)
class CaseOutcome:
    case_id: str
    expected: frozenset[str]
    fired: frozenset[str]
    must_not_fire: frozenset[str]
    assumed: tuple[str, ...]  # rules that fired on an assumed zone or time
    limitation: str | None

    @property
    def correct(self) -> bool:
        return self.fired == self.expected


def _check(case: RiskCase, seeds: RiskSeeds) -> list[str]:
    rules = {r.id for r in seeds.rules}
    activities = {a.code for a in seeds.activities}
    controls = {c.code for c in seeds.controls}
    problems = [
        f"{case.id}: unknown rule '{r}'"
        for r in (*case.expected_rules, *case.must_not_fire)
        if r not in rules
    ]
    problems += [
        f"{case.id}: unknown activity '{a.activity}'"
        for a in case.activities
        if a.activity not in activities
    ]
    problems += [
        f"{case.id}: unknown safeguard check '{c}'"
        for c in case.controls_missing
        if c not in controls
    ]
    problems += [
        f"{case.id}: {r} is both expected and must not fire"
        for r in set(case.expected_rules) & set(case.must_not_fire)
    ]
    return problems


def load_cases(path: Path = CASES_FILE, seeds: RiskSeeds | None = None) -> list[RiskCase]:
    seeds = seeds or get_seeds()
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    cases = [RiskCase.model_validate(json.loads(line)) for line in lines]
    problems = [p for case in cases for p in _check(case, seeds)]
    if problems:
        raise ValueError("Invalid risk cases:\n" + "\n".join(problems))
    return cases


def _at(value: str | None) -> datetime | None:
    if value is None:
        return None
    hour, minute = (int(part) for part in value.split(":"))
    return CASE_DAY.replace(hour=hour, minute=minute)


def run_case(case: RiskCase, knowledge: RiskKnowledge, controls: frozenset[str]) -> CaseOutcome:
    job = JobInput(
        activities=[
            JobActivity(a.key, a.activity, a.zone, _at(a.start), _at(a.end))
            for a in case.activities
        ],
        controls_in_place=controls - set(case.controls_missing),
    )
    detection = detect(job, knowledge)
    return CaseOutcome(
        case_id=case.id,
        expected=frozenset(case.expected_rules),
        fired=frozenset(f.rule_id for f in detection.findings),
        must_not_fire=frozenset(case.must_not_fire),
        assumed=tuple(f.rule_id for f in detection.findings if f.assumed),
        limitation=case.limitation,
    )


def _ratio(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 3) if denominator else None


def summarize(outcomes: list[CaseOutcome], rule_ids: list[str]) -> dict[str, Any]:
    per_rule: dict[str, dict[str, Any]] = {}
    for rule in rule_ids:
        tp = sum(rule in o.fired and rule in o.expected for o in outcomes)
        fp = sum(rule in o.fired and rule not in o.expected for o in outcomes)
        fn = sum(rule in o.expected and rule not in o.fired for o in outcomes)
        per_rule[rule] = {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": _ratio(tp, tp + fp),
            "recall": _ratio(tp, tp + fn),
        }
    tp = sum(r["tp"] for r in per_rule.values())
    fp = sum(r["fp"] for r in per_rule.values())
    fn = sum(r["fn"] for r in per_rule.values())
    traps = [o for o in outcomes if o.must_not_fire]
    return {
        "precision": _ratio(tp, tp + fp),
        "recall": _ratio(tp, tp + fn),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "trap_cases": len(traps),
        "trap_false_positives": sum(len(o.fired & o.must_not_fire) for o in traps),
        "cases": len(outcomes),
        "cases_correct": sum(o.correct for o in outcomes),
        "assumed_firings": sum(len(o.assumed) for o in outcomes),
        "per_rule": per_rule,
    }


def run_risk_eval(*, publish: bool, write: bool = True) -> dict[str, Any]:
    started = time.perf_counter()
    seeds = get_seeds()
    knowledge = RiskKnowledge.from_seeds(seeds)
    controls = frozenset(c.code for c in seeds.controls)
    cases = load_cases(seeds=seeds)
    outcomes = [run_case(case, knowledge, controls) for case in cases]
    titles = {c.id: c.title for c in cases}
    report: dict[str, Any] = {
        "kind": "risk",
        "name": "seeds",
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "config": {
            "knowledge": "YAML seeds (backend/app/risk/seed/)",
            "rules": {r.id: r.name for r in seeds.rules},
        },
        "dataset": {
            "cases": len(cases),
            "traps": sum(bool(c.must_not_fire) for c in cases),
            "expected_firings": sum(len(c.expected_rules) for c in cases),
            "limitations": sum(c.limitation is not None for c in cases),
        },
        "metrics": summarize(outcomes, [r.id for r in seeds.rules]),
        "wall_time_s": round(time.perf_counter() - started, 3),
        "notes": "Rules and cases were written by the same author; see ADR-052.",
        "per_case": [
            {
                "id": o.case_id,
                "title": titles[o.case_id],
                "correct": o.correct,
                "expected": sorted(o.expected),
                "fired": sorted(o.fired),
                "missed": sorted(o.expected - o.fired),
                "extra": sorted(o.fired - o.expected),
                "trap_sprung": sorted(o.fired & o.must_not_fire),
                "assumed": list(o.assumed),
                "limitation": o.limitation,
            }
            for o in outcomes
        ],
    }
    if write:
        write_report(report, publish)
    return report
